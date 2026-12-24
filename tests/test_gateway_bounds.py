"""Offline gateway ownership and config-entry rollback regressions."""
import asyncio
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import test_thinkhome_p9s as base


class TestGatewayBounds(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.a = a = base.ApplicationHarness()
        self.b = b = base.ApplicationHarness()
        a.setUp()
        b.setUp()
        b.rt.coord_id = b.client.state.coord_id = "001AC10499998881"
        a.entries["second"] = b.rt
        a.client.state._ensure_discovered(a.panel)
        a.client.state._ensure_discovered(a.tid)
        b.client.state._ensure_discovered(a.other)

    async def test_cross_gateway_binding_rejected_before_any_change(self):
        a = self.a
        foreign = bytes.fromhex(a.other).hex(":")
        for name, fields in (
            ("bind_kswitch_target", dict(panel_tid=a.panel, target_tid=foreign, write_panel=False)),
            ("bind_kswitch_target", dict(panel_tid=a.panel, target_tid=foreign)),
            ("bind_panel_climate", dict(panel_tid=a.panel, target_tid=foreign, wait_ack=False)),
            ("set_kswitch_setting", dict(tid=a.panel, setting="A0", set_cmd=1, mapping_type=1,
                                         mapping_sequence=foreign, mapping_route=1)),
            ("bind_panel_key", dict(panel_tid=a.panel, key_num=1, global_ch=1,
                                    target_tid=foreign, wait_ack=False)),
            ("start_panel_key_learning", dict(coord_id=a.coord, target_tid=foreign)),
        ):
            with self.subTest(service=name, fields=fields), self.assertRaises(a.pkg.HomeAssistantError):
                await a.service(name, **fields)
        await a.rx("816200000111000001", a.panel)
        self.assertFalse(a.client.state.kswitch_bindings or a.client._mapping_pending)
        self.assertFalse(a.client.state.panel_key_bindings or a.client.state.panel_learning_active)
        self.assertFalse(a.tx or self.b.tx)

    async def test_scene_checks_every_target_before_upload(self):
        a = self.a
        upload = a.client.async_upload_local_pattern = AsyncMock()
        for invalid in (a.other, "invalid", None):
            with self.subTest(target=invalid), self.assertRaises(a.pkg.HomeAssistantError):
                await a.service("upload_local_pattern", coord_id=a.coord, pattern_num=3,
                                items=[a.item, dict(a.item, target_tid=invalid)])
        self.b.client.state._ensure_discovered(a.tid)
        with self.assertRaises(a.pkg.HomeAssistantError):
            await a.service("upload_local_pattern", coord_id=a.coord, pattern_num=3, items=[a.item])
        upload.assert_not_awaited()
        self.assertFalse(a.tx or self.b.tx)

    async def test_same_gateway_normalized_binding_and_scene(self):
        a = self.a
        target = bytes.fromhex(a.tid).hex("-")
        await a.service("bind_kswitch_target", panel_tid=a.panel.lower(), target_tid=target,
                        write_panel=False)
        await a.rx("816200000111000001", a.panel)
        relay = await a.sent()
        self.assertEqual((relay[1:9], relay[13:].hex()), (bytes.fromhex(a.tid), "101500000100001001"))
        task = asyncio.create_task(a.service("upload_local_pattern", coord_id=a.coord, pattern_num=3,
                                             items=[dict(a.item, target_tid=target)]))
        scene = await a.sent()
        self.assertEqual((scene[1:9], scene[21:29]), (bytes.fromhex(a.coord), bytes.fromhex(a.tid)))
        await a.rx("1F920000031001010001", a.coord)
        await asyncio.wait_for(task, 1)
        self.assertFalse(self.b.tx)

    async def test_stale_restored_mapping_does_not_relay(self):
        a = self.a
        b = a.entries.pop("second")
        await a.service("bind_kswitch_target", panel_tid=a.panel, target_tid=a.other, write_panel=False)
        saved = a.client.state.export_panel_bindings()
        a.client.state.kswitch_bindings.clear()
        a.client.state.load_panel_bindings(saved)
        self.assertTrue(a.client.state.kswitch_bindings)
        a.entries["second"] = b
        await a.rx("816200000111000001", a.panel)
        self.assertFalse(a.tx or self.b.tx)

    async def test_queued_relay_rechecks_local_binding(self):
        a = self.a
        await a.service("bind_kswitch_target", panel_tid=a.panel, target_tid=a.tid, write_panel=False)
        async with a.client._tx_lock:
            task = asyncio.create_task(a.rx("816200000111000001", a.panel))
            await asyncio.sleep(0)
            await a.service("unbind_kswitch_target", panel_tid=a.panel, write_panel=False)
        await task
        self.assertFalse(a.tx)

    async def test_mapping_and_pattern_recheck_ownership_inside_tx_lock(self):
        a = self.a
        async with a.client._tx_lock:
            bind = asyncio.create_task(a.service("bind_kswitch_target", panel_tid=a.panel, target_tid=a.tid))
            upload = asyncio.create_task(a.service("upload_local_pattern", coord_id=a.coord,
                                                   pattern_num=3, items=[a.item]))
            await asyncio.sleep(0)
            self.b.client.state._ensure_discovered(a.tid)
        for task in (bind, upload):
            with self.assertRaises(a.pkg.HomeAssistantError):
                await task
        self.assertFalse(a.tx or a.client._mapping_pending or a.client._pattern_ack)

    async def test_queued_unbind_rechecks_ownership(self):
        a = self.a
        await a.service("bind_kswitch_target", panel_tid=a.panel, target_tid=a.tid, write_panel=False)
        async with a.client._tx_lock:
            task = asyncio.create_task(a.service("unbind_kswitch_target", panel_tid=a.panel))
            await asyncio.sleep(0)
            self.b.client.state._ensure_discovered(a.panel)
        with self.assertRaises(a.pkg.HomeAssistantError):
            await task
        self.assertFalse(a.tx or a.client._mapping_pending)
        self.assertIn((a.panel, 1, 0), a.client.state.kswitch_bindings)

    async def test_stale_mapping_does_not_block_other_panels(self):
        a = self.a
        second_panel = "AA03000000000162"
        a.client.state._ensure_discovered(second_panel)
        a.client._session_bound.add(second_panel)
        for panel in (a.panel, second_panel):
            await a.service("bind_kswitch_target", panel_tid=panel, target_tid=a.tid, write_panel=False)
        self.b.client.state._ensure_discovered(a.panel)
        await a.rx("811500000100001001")
        self.assertEqual([d[1:9] for d in a.tx], [bytes.fromhex(second_panel)])

    async def test_queued_global_write_rechecks_panel_type(self):
        from custom_components.thinkhome_p9s.const import HW_TYPE_P8C

        a = self.a
        async with a.client._tx_lock:
            tasks = [asyncio.create_task(a.service("set_kswitch_setting", tid=a.panel, setting=setting,
                                                   mode=2, rgb="1:2:3")) for setting in ("A3", "A4", "A5")]
            await asyncio.sleep(0)
            a.rt.terminals[a.panel].hw_type = HW_TYPE_P8C
        for task in tasks:
            with self.assertRaises(a.pkg.HomeAssistantError):
                await task
        self.assertFalse(a.tx)

    async def test_relay_is_not_a_panel_for_global_settings(self):
        from custom_components.thinkhome_p9s.const import HW_TYPE_P8C

        a = self.a
        a.rt.terminals[a.tid].hw_type = HW_TYPE_P8C
        with self.assertRaises(a.pkg.HomeAssistantError):
            await a.service("set_kswitch_setting", tid=a.tid, setting="A3", mode=2)
        self.assertFalse(a.tx)

    async def test_global_settings_require_discovered_panel_even_with_one_gateway(self):
        a = self.a
        del a.entries["second"]
        for setting in ("A3", "A4", "A5"):
            with self.subTest(setting=setting), self.assertRaises(a.pkg.HomeAssistantError):
                await a.service("set_kswitch_setting", tid=a.other, setting=setting, mode=2, rgb="1:2:3")
        self.assertFalse(a.tx)
        await a.service("set_kswitch_setting", tid=bytes.fromhex(a.panel).hex(":"), setting="A3", mode=2)
        self.assertEqual((a.tx[0][1:9], a.tx[0][18:21]), (bytes.fromhex(a.coord), bytes.fromhex("A30002")))


class TestGatewaySetupRollback(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from custom_components import thinkhome_p9s as pkg

        self.pkg = pkg
        self.client = base.P9SClient("192.0.2.10")
        self.client._run_loop = AsyncMock(side_effect=asyncio.Event().wait)
        self.client.stop = AsyncMock(wraps=self.client.stop)
        self.factory = self.enterContext(patch.object(pkg, "P9SClient", return_value=self.client))
        self.enterContext(patch.object(pkg, "Store", None))
        self.unload = []
        self.stop_unsub, self.update_unsub = Mock(), Mock()
        self.entry = SimpleNamespace(
            title="客厅", entry_id="entry", data={"host": "192.0.2.10", "coord_id": "001AC10499998880"}, options={},
            async_on_unload=self.unload.append, add_update_listener=Mock(return_value=self.update_unsub),
        )
        self.forward = AsyncMock()
        self.rollback = AsyncMock(return_value=True)
        self.hass = SimpleNamespace(
            data={}, bus=SimpleNamespace(async_listen_once=Mock(return_value=self.stop_unsub)),
            config_entries=SimpleNamespace(async_forward_entry_setups=self.forward,
                                           async_unload_platforms=self.rollback),
        )

    def assert_rolled_back(self):
        self.assertNotIn("entry", self.hass.data[self.pkg.DOMAIN])
        self.client.stop.assert_awaited_once()
        self.assertIsNone(self.client._task)
        self.assertFalse(self.client._event_callbacks)
        self.rollback.assert_awaited_once_with(self.entry, self.pkg.PLATFORMS)

    async def test_gateway_title_upgrade_and_dhcp(self):
        self.entry.title = "ThinkHome P9S (192.0.2.10 · 8880)"
        self.hass.config_entries.async_update_entry = lambda entry, **kw: vars(entry).update(kw)
        await self.pkg.async_setup_entry(self.hass, self.entry)
        self.addAsyncCleanup(self.client.stop)
        self.assertEqual(self.entry.title, "ThinkHome Local (192.0.2.10 · 8880)")
        move = self.factory.call_args.kwargs["on_host_changed"]
        move("192.0.2.11")
        self.assertEqual(self.entry.title, "ThinkHome Local (192.0.2.11 · 8880)")
        self.entry.title = "ThinkHome P9S (书房)"
        move("192.0.2.12")
        self.assertEqual(self.entry.data["host"], "192.0.2.12")
        self.assertEqual(self.entry.title, "ThinkHome P9S (书房)")

    async def test_platform_error_and_retry(self):
        self.forward.side_effect = ImportError("platform")
        with self.assertRaisesRegex(ImportError, "platform"):
            await self.pkg.async_setup_entry(self.hass, self.entry)
        self.assert_rolled_back()
        self.client._run_loop.assert_not_called()
        self.forward.side_effect = None
        self.assertTrue(await self.pkg.async_setup_entry(self.hass, self.entry))
        self.addAsyncCleanup(self.client.stop)
        await asyncio.sleep(0)
        self.client._run_loop.assert_awaited_once()
        self.assertEqual(len(self.client._event_callbacks), 1)
        for remove in reversed(self.unload):
            remove()
        self.assertFalse(self.client._event_callbacks)
        self.stop_unsub.assert_called_once()
        self.update_unsub.assert_called_once()

    async def test_cancel_during_platform_forwarding(self):
        entered = asyncio.Event()

        async def forward(entry, platforms):
            entered.set()
            await asyncio.Event().wait()

        self.forward.side_effect = forward
        task = asyncio.create_task(self.pkg.async_setup_entry(self.hass, self.entry))
        await asyncio.wait_for(entered.wait(), 1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assert_rolled_back()
        self.client._run_loop.assert_not_called()

    async def test_start_failure_stops_live_task_and_removes_listeners(self):
        start = self.client.start

        async def fail_after_start():
            await start()
            await asyncio.sleep(0)
            raise RuntimeError("partial start")

        self.client.start = fail_after_start
        with self.assertRaisesRegex(RuntimeError, "partial start"):
            await self.pkg.async_setup_entry(self.hass, self.entry)
        self.client._run_loop.assert_awaited_once()
        self.assert_rolled_back()
        self.stop_unsub.assert_called_once()
        self.update_unsub.assert_called_once()

    async def test_cancel_after_start_does_not_unload_replacement(self):
        started = asyncio.Event()
        start = self.client.start

        async def start_and_wait():
            await start()
            started.set()
            await asyncio.Event().wait()

        self.client.start = start_and_wait
        task = asyncio.create_task(self.pkg.async_setup_entry(self.hass, self.entry))
        await asyncio.wait_for(started.wait(), 1)
        entries = self.hass.data[self.pkg.DOMAIN]
        replacement = entries["entry"] = self.pkg.ThinkHomeRuntime(base.P9SClient("192.0.2.11"), "001AC10499998881")
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertIs(entries["entry"], replacement)
        self.rollback.assert_not_awaited()
        self.client.stop.assert_awaited_once()
        self.assertIsNone(self.client._task)
        self.assertFalse(self.client._event_callbacks)
        self.stop_unsub.assert_called_once()
        self.update_unsub.assert_called_once()
