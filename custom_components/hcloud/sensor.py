from homeassistant.components.sensor import SensorEntity
from homeassistant.helpers.entity import EntityCategory
from.settings import DOMAIN
KINDS={'cloud_viewers':('Cloud viewing leases','mdi:cloud-account-outline'),'lan_viewers':('LAN clients','mdi:lan-connect'),'cloud_stream':('Cloud state publishing','mdi:cloud-sync-outline'),'client_capabilities':('Client capabilities','mdi:cellphone-cog')}
async def async_setup_entry(hass,entry,async_add_entities):runtime=hass.data[DOMAIN][entry.entry_id];async_add_entities([HCloudDiagnostic(runtime,entry,kind)for kind in KINDS])
class HCloudDiagnostic(SensorEntity):
	_attr_should_poll=False;_attr_entity_category=EntityCategory.DIAGNOSTIC;_attr_has_entity_name=True
	def __init__(self,runtime,entry,kind):self.runtime=runtime;self.kind=kind;self._attr_translation_key=kind;self._attr_icon=KINDS[kind][1];self._attr_unique_id=f"hcloud_diagnostic:{entry.entry_id}:{kind}";self._attr_device_info={'identifiers':{(DOMAIN,runtime.settings['instance_id'])},'name':'HCloud','manufacturer':'HCloud','sw_version':runtime.bridge.integration_version}
	@property
	def available(self):return not self.runtime.closing and(self.kind not in('cloud_viewers','cloud_stream')or self.runtime.mqtt_status=='connected')
	@property
	def native_value(self):
		if self.kind=='cloud_viewers':return self.runtime.presence.cloud_active
		if self.kind=='lan_viewers':return self.runtime.lan.client_count if self.runtime.lan else 0
		if self.kind=='cloud_stream':
			if self.runtime.presence.legacy:return'legacy_compatible'
			return'realtime'if self.runtime.presence.cloud_streaming else'idle_paused'
		return len(self.runtime.presence.profiles())
	@property
	def extra_state_attributes(self):
		A={'hcloud_diagnostic':True}
		if self.kind=='client_capabilities':A['clients']=self.runtime.presence.profiles()
		if self.kind=='cloud_viewers':A['legacy_clients']=len(self.runtime.presence.legacy)
		return A
	async def async_added_to_hass(self):await super().async_added_to_hass();self.runtime.diagnostic_listeners.add(self.async_write_ha_state);self.async_on_remove(lambda:self.runtime.diagnostic_listeners.discard(self.async_write_ha_state))
