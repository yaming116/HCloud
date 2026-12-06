from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import secrets
try:import probatio as schema
except ImportError:import voluptuous as schema
from homeassistant.components import http,panel_custom,websocket_api
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import area_registry,device_registry,entity_registry
from.lan_address import lan_endpoint,websocket_endpoint
from.remote_rules import async_remote_rule
from.runtime import collect_candidates
from.settings import CATEGORIES,CHANNELS,DEFAULTS,DEVICE_TYPES,DOMAIN,MAX_ENTITIES,SHORTCUT_ICONS,SettingsError,cloud_registration_required,connection_channel,normalize_settings,select_entities
EDITABLE=frozenset(DEFAULTS)-{'name','instance_id','pairing_key','transport_mode','mqtt_registration_required'}
TRANSITION_STATES=ConfigEntryState.SETUP_IN_PROGRESS,getattr(ConfigEntryState,'UNLOAD_IN_PROGRESS',ConfigEntryState.SETUP_IN_PROGRESS)
def revision(settings):return sha256(json.dumps(settings,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def build_draft(saved,changes):
	if not isinstance(changes,dict)or set(changes)-(EDITABLE|{'channel'}):raise SettingsError('settings','invalid_selection')
	D=connection_channel(saved);B=changes.get('channel',D)
	if B not in CHANNELS and B!=D:raise SettingsError('channel','invalid_mode')
	for C in('broker_host','broker_port','client_url','clients'):
		if C in changes and changes[C]!=saved[C]:raise SettingsError(C,'invalid_mode')
	A={**saved,**{A:deepcopy(B)for(A,B)in changes.items()if A!='channel'}}
	if B in CHANNELS:A['transport_mode']='anonymous';A.update(CHANNELS[B])
	if A['transport_mode']=='anonymous'and not A['pairing_key']:A['pairing_key']=secrets.token_hex(32)
	return normalize_settings(A)
def preview(hass,settings):A=select_entities(settings,collect_candidates(hass));return{'entity_count':len(A),'device_count':len({A['device_id']or A['entity_id']for A in A}),'read_only_count':sum(A['read_only']for A in A),'sensitive_count':sum(A['entity_id'].split('.')[0]in('lock','alarm_control_panel','siren')for A in A),'over_limit':len(A)>MAX_ENTITIES,'entities':[{'entity_id':A['entity_id'],'name':A['name'],'area':A['area'],'read_only':A['read_only'],'available':A['state']!='unavailable'and(A['state']!='unknown'or A['entity_id'].split('.')[0]in('scene','button','input_button','event'))}for A in A]}
def connection_status(hass,entry,settings):
	A=hass.data.get(DOMAIN,{}).get(entry.entry_id);D=A and(A.closing or A.settings!=settings)
	if entry.disabled_by:B='unavailable'
	elif entry.state is ConfigEntryState.SETUP_RETRY:B='retrying'
	elif entry.state in TRANSITION_STATES:B='connecting'
	elif entry.state is ConfigEntryState.LOADED and A:B='connecting'if D else A.mqtt_status
	else:B='unavailable'
	C={'state':'stopped','clients':0,'endpoint':''}
	if not settings['lan_enabled']or settings['transport_mode']!='anonymous':C['state']='disabled'
	elif not entry.disabled_by:
		if entry.state in TRANSITION_STATES or entry.state is ConfigEntryState.SETUP_RETRY or entry.state is ConfigEntryState.LOADED and D:C['state']='starting'
		elif entry.state is ConfigEntryState.LOADED and A and A.lan and not A.lan.closed:C={'state':'running','clients':A.lan.client_count,'endpoint':lan_endpoint(hass,settings)}
	return{'channel':connection_channel(settings),'state':B,'lan':C}
def panel_snapshot(hass,entry):settings=normalize_settings({**entry.data,**entry.options});B=device_registry.async_get(hass);A=[B.async_get(A)if isinstance(A,str)else A for A in B.devices];C={A.device_id for A in entity_registry.async_get(hass).entities.values()if A.domain in CATEGORIES and A.device_id};D=area_registry.async_get(hass).async_list_areas();return{'entry_id':entry.entry_id,'name':settings['name'],'revision':revision(settings),'instance_id':settings['instance_id'],'registration_required':cloud_registration_required(settings),'settings':{**{A:deepcopy(settings[A])for A in EDITABLE},'channel':connection_channel(settings),'lan_url':websocket_endpoint(settings['lan_url'])if settings['lan_url']else''},'preview':preview(hass,settings),'state':entry.state.value,'connection':connection_status(hass,entry,settings),'catalog':{'domains':sorted(CATEGORIES),'device_types':sorted(DEVICE_TYPES),'shortcut_icons':SHORTCUT_ICONS,'devices':[{'value':A.id,'label':A.name_by_user or A.name or A.id}for A in A if A.id in C],'areas':[{'value':A.id,'label':A.name}for A in D],'entities':[{'value':A['entity_id'],'label':A['name'],'device_id':A['device_id'],'area':A['area']}for A in collect_candidates(hass)]}}
@websocket_api.websocket_command({schema.Required('type'):'hcloud/panel',schema.Required('action'):schema.In(['load','status','preview','save','pairing','remote_rule']),schema.Optional('entry_id'):str,schema.Optional('entity_id'):str,schema.Optional('settings',default={}):dict,schema.Optional('revision'):str,schema.Optional('confirm_empty',default=False):bool,schema.Optional('rotate_key',default=False):bool,schema.Optional('confirm_rotation',default=False):bool})
@websocket_api.require_admin
@websocket_api.async_response
async def websocket_panel(hass,connection,msg):
	D=msg.get('entry_id');F=hass.config_entries.async_entries(DOMAIN);entry=next((A for A in F if not D or A.entry_id==D),None)
	if entry is None:connection.send_error(msg['id'],'not_found','HCloud integration not found');return
	saved=normalize_settings({**entry.data,**entry.options});B=msg['action']
	try:
		if B=='pairing':
			from.pairing import TTL,async_pairing_url as G
			if saved['transport_mode']!='anonymous':raise SettingsError('channel','pairing_requires_anonymous')
			A={'url':await G(hass,entry,saved['clients'][0]),'expires_in':TTL}
		elif B=='load':A=panel_snapshot(hass,entry)
		elif B=='status':A=connection_status(hass,entry,saved)
		elif B=='remote_rule':A=await async_remote_rule(hass,msg.get('entity_id',''))
		else:
			C=build_draft(saved,msg.get('settings',{}));A=preview(hass,C)
			if B=='save':
				if msg.get('revision')!=revision(saved):raise SettingsError('settings','conflict')
				if A['over_limit']:raise SettingsError('settings','too_many_entities')
				if not A['entity_count']and not msg.get('confirm_empty'):raise SettingsError('settings','empty_confirmation_required')
				if msg.get('rotate_key'):
					if C['transport_mode']!='anonymous':raise SettingsError('channel','pairing_requires_anonymous')
					if not msg.get('confirm_rotation'):raise SettingsError('settings','rotation_confirmation_required')
					C['pairing_key']=secrets.token_hex(32)
				hass.config_entries.async_update_entry(entry,options={A:B for(A,B)in C.items()if A not in('name','instance_id')});A=panel_snapshot(hass,entry)
	except SettingsError as E:connection.send_error(msg['id'],E.code,E.field);return
	connection.send_result(msg['id'],A)
async def async_setup_panel(hass):
	A=Path(__file__).parent/'frontend'
	if hasattr(hass.http,'async_register_static_paths'):await hass.http.async_register_static_paths([http.StaticPathConfig('/api/hcloud/static',str(A),False)])
	else:hass.http.register_static_path('/api/hcloud/static/panel.js',str(A/'panel.js'),False);hass.http.register_static_path('/api/hcloud/static/guide.js',str(A/'guide.js'),False);hass.http.register_static_path('/api/hcloud/static/brand.png',str(A/'brand.png'),False);hass.http.register_static_path('/api/hcloud/static/official-account-qr.jpeg',str(A/'official-account-qr.jpeg'),False)
	websocket_api.async_register_command(hass,websocket_panel);await panel_custom.async_register_panel(hass,frontend_url_path='hcloud',webcomponent_name='hcloud-settings',sidebar_title='HCloud',sidebar_icon='mdi:home-automation',module_url='/api/hcloud/static/panel.js?v=23',embed_iframe=False,require_admin=True,config_panel_domain=DOMAIN)
