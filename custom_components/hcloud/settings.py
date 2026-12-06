from copy import deepcopy
import re
from.bridge import IDENTIFIER
from.capabilities import CATEGORIES,LOCATION_DOMAINS
from.lan_address import lan_origin
DOMAIN='hcloud'
MAX_ENTITIES=500
SHORTCUT_DOMAINS={'scene','script','input_button','automation'}
SHORTCUT_ICONS={'sparkles':'mdi:creation','play':'mdi:play','circle-play':'mdi:play-circle-outline','workflow':'mdi:robot-outline','house':'mdi:home-outline','log-out':'mdi:logout','clapperboard':'mdi:movie-open-outline','moon':'mdi:weather-night','sun':'mdi:white-balance-sunny','shield-check':'mdi:shield-check-outline','lightbulb':'mdi:lightbulb-outline','power':'mdi:power'}
DEFAULT_CHANNEL='emqx'
CHANNELS={DEFAULT_CHANNEL:{'broker_host':'broker.emqx.io','broker_port':8883,'client_url':'wss://broker.emqx.io:8084/mqtt'},'mosquitto':{'broker_host':'test.mosquitto.org','broker_port':8886,'client_url':'wss://test.mosquitto.org:8081/mqtt'},'hcloud':{'broker_host':'mqttx.jtsh.top','broker_port':443,'client_url':'wss://mqttx.jtsh.top/mqtt'}}
ENTITY_ID=re.compile('^[a-z_][a-z0-9_]*\\.[a-z0-9_]+$')
DEVICE_TYPES={'washer':('appliances','washing-machine'),'dryer':('appliances','washing-machine'),'dishwasher':('appliances','cooking-pot'),'oven':('appliances','cooking-pot'),'fridge':('appliances','refrigerator'),'purifier':('appliances','droplets')}
FILTER_LISTS='include_devices','include_entities','include_areas','exclude_devices','exclude_entities','exclude_areas','read_only_devices','read_only_entities','home_devices'
DEFAULTS={'name':'HCloud','instance_id':'home','clients':['phone_owner'],'transport_mode':'acl',**CHANNELS['emqx'],'pairing_key':'','mqtt_registration_required':False,'lan_enabled':True,'lan_url':'','exposure_mode':'whitelist','domains':sorted(set(CATEGORIES)-LOCATION_DOMAINS),**{A:[]for A in FILTER_LISTS},'include_auxiliary':False,'allow_sensitive':False,'device_types':{},'remote_commands':{},'remote_command_labels':{},'remote_devices':{},'home_shortcuts_mode':'automatic','home_shortcuts':[],'home_shortcut_icons':{},'weather_entity':''}
class SettingsError(ValueError):
	def __init__(self,field,code):self.field=field;self.code=code;super().__init__(code)
def connection_channel(settings):
	if settings['transport_mode']=='acl':return'ha_mqtt'
	for(A,B)in CHANNELS.items():
		if all(settings[field]==value for(field,value)in B.items()):return A
	return'custom'
def cloud_registration_required(settings):A=connection_channel(settings);return A=='hcloud'or settings['mqtt_registration_required']and A=='custom'and settings['broker_host']not in{A['broker_host']for A in CHANNELS.values()}
def valid_entity(value,domain=None):return isinstance(value,str)and bool(ENTITY_ID.fullmatch(value))and value.split('.',1)[0]in CATEGORIES and(domain is None or value.startswith(f"{domain}."))
def normalize_settings(value):
	settings=deepcopy(DEFAULTS);settings.update(deepcopy(value));settings.pop('camera_urls',None);F=settings['name']
	if not isinstance(F,str)or not 1<=len(F.strip())<=64:raise SettingsError('name','invalid_name')
	settings['name']=F.strip();M=settings['instance_id']
	if not isinstance(M,str)or not IDENTIFIER.fullmatch(M):raise SettingsError('instance_id','invalid_identifier')
	C=settings['clients']
	if not isinstance(C,list)or not 1<=len(C)<=100 or any(not isinstance(A,str)or not IDENTIFIER.fullmatch(A)for A in C):raise SettingsError('clients','invalid_clients')
	settings['clients']=list(dict.fromkeys(C))
	if settings['transport_mode']not in('acl','anonymous'):raise SettingsError('transport_mode','invalid_mode')
	for field in('lan_enabled','mqtt_registration_required'):
		if type(settings[field])is not bool:raise SettingsError(field,'invalid_boolean')
	if settings['lan_url']!='':
		try:settings['lan_url']=lan_origin(settings['lan_url'])
		except ValueError:raise SettingsError('lan_url','invalid_lan_url')from None
	G=settings['broker_host']
	if not isinstance(G,str)or len(G)>253 or any(not re.fullmatch('[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?',A)for A in G.split('.')):raise SettingsError('broker_host','invalid_broker')
	N=settings['broker_port']
	if type(N)is not int or not 1<=N<=65535:raise SettingsError('broker_port','invalid_broker')
	B=settings['pairing_key']
	if not isinstance(B,str)or B and not re.fullmatch('[a-fA-F0-9]{64}',B)or settings['transport_mode']=='anonymous'and not B:raise SettingsError('pairing_key','invalid_pairing_key')
	settings['pairing_key']=B.lower();H=settings['client_url'];D=re.fullmatch('wss://([a-zA-Z0-9](?:[a-zA-Z0-9.-]*[a-zA-Z0-9])?)(?::([0-9]{1,5}))?(/[^\\s?#\\\\]*)?',H)if isinstance(H,str)and len(H)<=512 else None
	if not D or D[2]and not 1<=int(D[2])<=65535 or any(not A or len(A)>63 or A.startswith('-')or A.endswith('-')for A in D[1].split('.')):raise SettingsError('client_url','invalid_client_url')
	if settings['exposure_mode']not in('whitelist','automatic'):raise SettingsError('exposure_mode','invalid_mode')
	I=settings['domains']
	if not isinstance(I,list)or any(not isinstance(domain,str)or domain not in CATEGORIES and domain!='camera'for domain in I):raise SettingsError('domains','invalid_domains')
	settings['domains']=list(dict.fromkeys(domain for domain in I if domain!='camera'))
	if settings['weather_entity']!=''and not valid_entity(settings['weather_entity'],'weather'):raise SettingsError('weather_entity','invalid_selection')
	for field in FILTER_LISTS:
		A=settings[field]
		if not isinstance(A,list)or len(A)>1000 or any(not isinstance(A,str)or not 1<=len(A)<=128 for A in A):raise SettingsError(field,'invalid_selection')
		if field.endswith('entities'):
			A=[A for A in A if not(A.startswith('camera.')and ENTITY_ID.fullmatch(A))]
			if any(not valid_entity(A)for A in A):raise SettingsError(field,'invalid_selection')
		settings[field]=list(dict.fromkeys(A))
	for field in('allow_sensitive','include_auxiliary'):
		if type(settings[field])is not bool:raise SettingsError(field,'invalid_boolean')
	if settings['home_shortcuts_mode']not in('automatic','manual','hidden'):raise SettingsError('home_shortcuts_mode','invalid_mode')
	E=settings['home_shortcuts']
	if not isinstance(E,list)or any(not valid_entity(A)or A.split('.',1)[0]not in SHORTCUT_DOMAINS for A in E)or len(set(E))!=len(E):raise SettingsError('home_shortcuts','invalid_shortcuts')
	O=settings['home_shortcut_icons']
	if not isinstance(O,dict)or any(not valid_entity(A)or A.split('.',1)[0]not in SHORTCUT_DOMAINS or not isinstance(B,str)or B not in SHORTCUT_ICONS for(A,B)in O.items()):raise SettingsError('home_shortcut_icons','invalid_shortcuts')
	P=settings['device_types']
	if not isinstance(P,dict)or any(not isinstance(A,str)or not 1<=len(A)<=128 or not isinstance(B,str)or B not in DEVICE_TYPES for(A,B)in P.items()):raise SettingsError('device_types','invalid_device_type')
	J=settings['remote_commands']
	if not isinstance(J,dict)or any(not valid_entity(B,'remote')or not isinstance(A,list)or len(A)>100 or any(not isinstance(A,str)or not 1<=len(A.strip())<=128 for A in A)for(B,A)in J.items()):raise SettingsError('remote_commands','invalid_commands')
	settings['remote_commands']={B:list(dict.fromkeys(A))for(B,A)in J.items()if A};K=settings['remote_command_labels']
	if not isinstance(K,dict)or any(not valid_entity(B,'remote')or not isinstance(A,dict)or len(A)>100 or any(not isinstance(A,str)or not 1<=len(A.strip())<=128 or not isinstance(B,str)or not 1<=len(B.strip())<=48 for(A,B)in A.items())for(B,A)in K.items()):raise SettingsError('remote_command_labels','invalid_commands')
	settings['remote_command_labels']={B:{B:A[B].strip()for B in C if B in A}for(B,C)in settings['remote_commands'].items()if(A:=K.get(B))and any(B in A for B in C)};L=settings['remote_devices']
	if not isinstance(L,dict)or any(not valid_entity(B,'remote')or not isinstance(A,str)or not 1<=len(A.strip())<=128 for(B,A)in L.items()):raise SettingsError('remote_devices','invalid_commands')
	settings['remote_devices']={A:B.strip()for(A,B)in L.items()};return settings
def select_entities(settings,candidates):
	H=set(settings['domains']);I=set(settings['include_devices']);D=set(settings['include_entities']);E=set(settings['include_areas']);J=set(settings['exclude_devices']);K=set(settings['exclude_entities']);L=set(settings['exclude_areas']);M=set(settings['read_only_devices']);N=set(settings['read_only_entities']);F=[]
	for A in candidates:
		B=A['entity_id'];C,G=A.get('device_id'),A.get('area_id');domain=B.split('.',1)[0]
		if domain not in H:continue
		if domain in LOCATION_DOMAINS and B not in D:continue
		if A.get('disabled')or A.get('hidden'):continue
		if A.get('entity_category')and not settings['include_auxiliary']:continue
		if E and G not in E:continue
		if settings['exposure_mode']=='whitelist'and B not in D and C not in I:continue
		if B in K or C in J or G in L:continue
		F.append({**A,'read_only':B in N or C in M})
	return F
