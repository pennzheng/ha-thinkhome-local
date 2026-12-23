"""Config flow and Options flow for ThinkHome P9S Local (instant setup, live discovery)."""
from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import callback

from .const import (
    CONF_AC_SCAN_ONCE,
    CONF_COORD_ID,
    CONF_READ_ONLY,
    CONF_RESCAN_NOW,
    CONF_SUBNET,
    DEFAULT_PORT,
    DOMAIN,
)
from .discovery import (
    DiscoveredGateway,
    async_discover_lan_gateways,
    async_probe_p9s,
    detect_local_subnet_prefix,
)

_LOGGER = logging.getLogger(__name__)


class ThinkHomeP9SConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Fast (~2s) UI onboarding: find P9S gateway, then let runtime discover all devices live."""

    VERSION = 3

    def __init__(self) -> None:
        self._discovered_gateways: dict[str, DiscoveredGateway] = {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Choose automatic LAN discovery or manual IP entry."""
        return self.async_show_menu(
            step_id="user",
            menu_options=["scan_lan", "manual"],
        )

    async def async_step_scan_lan(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Scan local /24 subnet via UDP 1011 + multi-round TCP 3030 (CMD 0x02/0x03)."""
        errors: dict[str, str] = {}
        default_subnet = detect_local_subnet_prefix() or "192.168.0"

        if user_input is not None:
            subnet = str(user_input.get(CONF_SUBNET, "")).strip().rstrip(".") or default_subnet
            port = int(user_input.get(CONF_PORT, DEFAULT_PORT))
            try:
                gateways = await async_discover_lan_gateways(
                    subnet_prefix=subnet,
                    port=port,
                    rounds=2,
                    round_interval=10.0,
                )
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Unexpected error during ThinkHome P9S LAN scan")
                errors["base"] = "unknown"
            else:
                if not gateways:
                    errors["base"] = "no_gateways_found"
                elif len(gateways) == 1:
                    gw = gateways[0]
                    return await self._async_create_gateway_entry(gw.host, gw.port, gw.coord_id)
                else:
                    self._discovered_gateways = {gw.host: gw for gw in gateways}
                    return await self.async_step_select_gateway()

        schema = vol.Schema(
            {
                vol.Required(CONF_SUBNET, default=default_subnet): str,
                vol.Required(CONF_PORT, default=DEFAULT_PORT): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=65535)
                ),
            }
        )
        return self.async_show_form(step_id="scan_lan", data_schema=schema, errors=errors)

    async def async_step_select_gateway(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Pick one P9S gateway when multiple gateways are discovered on the LAN."""
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST]
            gw = self._discovered_gateways.get(host)
            if gw is not None:
                return await self._async_create_gateway_entry(gw.host, gw.port, gw.coord_id)
            errors["base"] = "cannot_connect"

        choices = {
            host: f"{host}:{gw.port} ({gw.coord_id})"
            for host, gw in self._discovered_gateways.items()
        }
        schema = vol.Schema({vol.Required(CONF_HOST): vol.In(choices)})
        return self.async_show_form(step_id="select_gateway", data_schema=schema, errors=errors)

    async def async_step_manual(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Manual IP + port entry validated via fast read-only CMD 0x02/0x03 handshake."""
        errors: dict[str, str] = {}

        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            port = int(user_input.get(CONF_PORT, DEFAULT_PORT))
            try:
                coord_id = await async_probe_p9s(host, port, timeout=10.0)
            except (ConnectionError, OSError, TimeoutError) as err:
                _LOGGER.warning(
                    "Probe to ThinkHome P9S %s:%s failed: %s", host, port, str(err) or type(err).__name__
                )
                errors["base"] = "cannot_connect"
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Unexpected error probing ThinkHome P9S %s:%s", host, port)
                errors["base"] = "unknown"
            else:
                return await self._async_create_gateway_entry(host, port, coord_id)

        schema = vol.Schema(
            {
                vol.Required(CONF_HOST): str,
                vol.Required(CONF_PORT, default=DEFAULT_PORT): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=65535)
                ),
            }
        )
        return self.async_show_form(step_id="manual", data_schema=schema, errors=errors)

    async def _async_create_gateway_entry(
        self, host: str, port: int, coord_id: str
    ) -> config_entries.ConfigFlowResult:
        """Create minimal ConfigEntry; all sub-devices are discovered live from P9S."""
        cid = coord_id.upper()
        await self.async_set_unique_id(cid)
        self._abort_if_unique_id_configured(
            updates={
                CONF_HOST: host,
                CONF_PORT: port,
                CONF_COORD_ID: cid,
            }
        )

        suffix = cid[-4:]
        return self.async_create_entry(
            title=f"ThinkHome P9S ({host} · {suffix})",
            data={
                CONF_HOST: host,
                CONF_PORT: port,
                CONF_COORD_ID: cid,
            },
            options={
                CONF_READ_ONLY: False,
                CONF_RESCAN_NOW: False,
            },
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> ThinkHomeP9SOptionsFlow:
        return ThinkHomeP9SOptionsFlow(config_entry)


class ThinkHomeP9SOptionsFlow(config_entries.OptionsFlow):
    """Runtime options: optional global read-only switch and on-demand live RS-485 re-scan."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self._entry = config_entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        opts = self._entry.options
        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_READ_ONLY,
                    default=bool(opts.get(CONF_READ_ONLY, False)),
                ): bool,
                vol.Optional(
                    CONF_RESCAN_NOW,
                    default=False,
                ): bool,
                vol.Optional(CONF_AC_SCAN_ONCE, default=False): bool,
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
