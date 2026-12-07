import logging
from.settings import DOMAIN,normalize_settings
MINIMUM_HA_VERSION='2024.4.4'
_LOGGER=logging.getLogger(__name__)
def supports_home_assistant(version):from awesomeversion import AwesomeVersion as A;return A(version)>=A(MINIMUM_HA_VERSION)
def CONFIG_SCHEMA(config):from homeassistant.helpers import config_validation as A;return A.config_entry_only_config_schema(DOMAIN)(config)
async def async_setup(hass,config):
	from homeassistant.const import __version__
	if not supports_home_assistant(__version__):_LOGGER.error('HCloud requires Home Assistant Core %s or newer; found %s',MINIMUM_HA_VERSION,__version__);return False
	from.pairing import PairingView as A;from.lan import LocalView as B;hass.http.register_view(A(hass));hass.http.register_view(B(hass));from.panel import async_setup_panel as C;await C(hass);return True
async def async_setup_entry(hass,entry):
	from homeassistant.exceptions import ConfigEntryNotReady as C;from.runtime import HCloudRuntime as E;A=normalize_settings({**entry.data,**entry.options})
	if A['transport_mode']=='acl':
		from homeassistant.components import mqtt;from homeassistant.setup import async_setup_component as F
		if not await F(hass,'mqtt',{})or not await mqtt.async_wait_for_mqtt_client(hass):raise C('Configure the Home Assistant MQTT integration first')
	B=E(hass,A)
	try:await B.async_start()
	except Exception as D:
		await B.async_stop()
		if A['transport_mode']=='anonymous'and not A['lan_enabled']and isinstance(D,OSError):raise C('Anonymous MQTT connection failed; check broker and TLS')from D
		raise
	hass.data.setdefault(DOMAIN,{})[entry.entry_id]=B
	try:await hass.config_entries.async_forward_entry_setups(entry,['sensor'])
	except Exception:
		hass.data[DOMAIN].pop(entry.entry_id,None)
		if not hass.data[DOMAIN]:hass.data.pop(DOMAIN)
		await B.async_stop();raise
	entry.async_on_unload(entry.add_update_listener(async_update_options));return True
async def async_update_options(hass,entry):
	A=hass.data.get(DOMAIN,{}).get(entry.entry_id);B=normalize_settings({**entry.data,**entry.options})
	if A:await A.announce_migration(B)
	await hass.config_entries.async_reload(entry.entry_id)
async def async_unload_entry(hass,entry):
	if not await hass.config_entries.async_unload_platforms(entry,['sensor']):return False
	A=hass.data.get(DOMAIN,{});B=A.pop(entry.entry_id,None)
	if B:await B.async_stop()
	C=hass.data.get('hcloud_pairing',{})
	for(D,E)in list(C.items()):
		if E['entry_id']==entry.entry_id:C.pop(D,None)
	if not A:hass.data.pop(DOMAIN,None)
	return True
async def async_remove_entry(hass,entry):from homeassistant.helpers.storage import Store;from.light_history import STORAGE_KEY as A;await Store(hass,1,A).async_remove()
