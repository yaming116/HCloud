import re
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry
from homeassistant.helpers.entity_component import DATA_INSTANCES
from homeassistant.helpers.storage import Store
PRESETS={'androidtv_remote':('POWER','DPAD_UP','DPAD_DOWN','DPAD_LEFT','DPAD_RIGHT','DPAD_CENTER','BACK','HOME','VOLUME_UP','VOLUME_DOWN','VOLUME_MUTE','MEDIA_PLAY_PAUSE'),'apple_tv':('wakeup','suspend','up','down','left','right','select','menu','home','volume_up','volume_down','play','pause'),'demo':('power','up','down','left','right','ok','back','home','volume_up','volume_down')}
def _editor_name(value):return isinstance(value,str)and 1<=len(value)<=128 and value==value.strip()and'\r'not in value and'\n'not in value
async def async_remote_rule(hass,entity_id):
	if not entity_id.startswith('remote.')or not hass.states.get(entity_id):return{'kind':'missing'}
	A=entity_registry.async_get(hass).async_get(entity_id)
	if A and A.disabled_by:return{'kind':'manual'}
	if A:B=A.platform
	else:E=hass.data.get(DATA_INSTANCES,{}).get('remote');C=E.get_entity(entity_id)if E else None;B=C.platform.platform_name if C and C.platform else None
	if B in PRESETS:return{'kind':'preset','commands':list(PRESETS[B])}
	if B!='broadlink'or not A:return{'kind':'manual'}
	if not re.fullmatch('[a-zA-Z0-9:_-]{1,128}',A.unique_id):return{'kind':'unreadable'}
	try:D=await Store(hass,1,f"broadlink_remote_{A.unique_id}_codes").async_load()
	except(HomeAssistantError,OSError,ValueError):return{'kind':'unreadable'}
	F=[]
	if D is not None and not isinstance(D,dict):return{'kind':'unreadable'}
	for(G,H)in(D or{}).items():
		if not _editor_name(G)or not isinstance(H,dict):continue
		I=[A for A in H if _editor_name(A)and not A.startswith('b64:')and not re.search('\\s+\\|\\s+',A)]
		if I:F.append({'device':G,'commands':I})
	return{'kind':'learned','targets':F}
