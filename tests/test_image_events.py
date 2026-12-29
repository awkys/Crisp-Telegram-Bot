"""Check synthetic Crisp images against the replay and the mocked delivery path."""

import asyncio
from unittest.mock import patch

from replay import replay_session
from support import BOT_NICKNAME
from tests.test_apple_accounts import BotTestCase


class ImageEventTests(BotTestCase):
    def load_rules(self, filename):
        self.handler.config["autoreply"] = {}

    def setUp(self):
        super().setUp()
        self.session = self.handler.callbackContext.bot_data["session"]
        lookup = patch.object(self.handler, "build_session_info", return_value=dict(self.info, message="资料"))
        self.lookup = lookup.start()
        self.addCleanup(lookup.stop)

    def event(self, stamp, content, kind="text", source="user"):
        return {**self.message, "timestamp": stamp, "fingerprint": stamp, "from": source,
                "type": kind, "content": content}

    async def test_operator_image_stops_pending_and_subsequent_replies(self):
        first = self.event(100, "节点超时")
        photo = self.event(500, {"url": "private-url"}, "image", "operator")
        follow = self.event(3000, "苹果账号")
        rows = replay_session([first, photo, follow], {})
        self.assertEqual([row["outcome"] for row in rows], ["paused", "paused"])

        self.handler.batcher.delay = 60
        task = asyncio.create_task(self.handler.messageForward(first))
        await asyncio.sleep(0)
        self.assertTrue(self.handler.batcher.pending("session"))
        await self.handler.operatorReply(photo)
        await asyncio.wait_for(task, 2)
        await self.handler.messageForward(follow)
        self.assertIn("manualUntil", self.session)
        self.crisp.assert_not_called()
        self.handler.client.website.mark_messages_read_in_conversation.assert_not_called()
        self.assertNotIn("private-url", str(self.telegram.mock_calls))

    async def test_bot_echo_and_other_site_do_not_pause(self):
        photo = self.event(100, {}, "image", "operator")
        await self.handler.operatorReply(dict(photo, website_id="other"))
        echo = dict(photo, user={"nickname": BOT_NICKNAME})
        await self.handler.operatorReply(echo)
        self.assertNotIn("manualUntil", self.session)
        question = self.event(3000, "苹果账号")
        row, = replay_session([echo, question], {})
        await self.handler.messageForward(question)
        self.assertEqual(row["outcome"], "answered")
        self.assertEqual(self.crisp.call_args.args[2]["content"], row["reply"])

    async def test_image_context_without_forwarding_new_attachment_formats(self):
        for kind, content in (
            ("image", {"url": "private-url", "name": "other@example.org"}),
            ("file", {"type": "image", "url": "private-url"}),
            ("file", {"type": "image/png"}),
            ("file", "image/jpeg"),
        ):
            with self.subTest(kind=kind, content=content):
                self.session.clear()
                self.session.update(topicId=20, messageId=30, enableAI=False)
                self.crisp.reset_mock()
                photo = self.event(100, content, kind)
                follow = self.event(3000, "这是怎么了？")
                rows = replay_session([photo, follow], {})
                self.assertEqual([row["topic"] for row in rows], ["图片", "截图核实"])
                await self.handler.messageForward(photo)
                self.assertIsNone(self.lookup.call_args.args[1])
                self.assertIn("lastImageAt", self.session)
                await self.handler.messageForward(follow)
                self.assertEqual(self.crisp.call_args.args[2]["content"], rows[1]["reply"])
                self.assertIn("manualUntil", self.session)
                self.telegram.send_photo.assert_not_awaited()
                for private in ("private-url", "other@example.org"):
                    self.assertNotIn(private, str((self.session, self.telegram.mock_calls, rows)))
