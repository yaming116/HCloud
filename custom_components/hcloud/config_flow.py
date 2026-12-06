from copy import deepcopy
import secrets
try:import probatio as schema
except ImportError:import voluptuous as schema
from homeassistant import config_entries,data_entry_flow
from homeassistant.const import __version__
from homeassistant.core import callback
from homeassistant.helpers import device_registry,entity_registry,selector
from.import MINIMUM_HA_VERSION,supports_home_assistant
from.runtime import collect_candidates
from.settings import CATEGORIES,CHANNELS,DEFAULT_CHANNEL,DEFAULTS,DEVICE_TYPES,DOMAIN,MAX_ENTITIES,SettingsError,connection_channel,normalize_settings,select_entities
EXPOSURE_FIELDS='exposure_mode','domains','include_areas','include_devices','include_entities','exclude_areas','exclude_devices','exclude_entities','include_auxiliary'
SECURITY_FIELDS='allow_sensitive','read_only_devices','read_only_entities'
EXPOSURE_ADVANCED='include_entities','exclude_areas','exclude_entities','include_auxiliary'
SECURITY_ADVANCED='read_only_entities',
section=getattr(data_entry_flow,'section',None)
def channel_selector():return choice(list(CHANNELS),'channel')
def choice(options,translation_key):return selector.SelectSelector(selector.SelectSelectorConfig(options=options,mode=selector.SelectSelectorMode.DROPDOWN,translation_key=translation_key))
def entities(domain=None,multiple=True):A=[domain]if domain else sorted(CATEGORIES);return selector.EntitySelector(selector.EntitySelectorConfig(filter={'domain':A},multiple=multiple))
def devices(multiple=True):return selector.DeviceSelector(selector.DeviceSelectorConfig(entity={'domain':sorted(CATEGORIES)},multiple=multiple))
class PolicyForms:
	draft=None;is_options=False
	def form_schema(self,fields,advanced=()):
		A={schema.Required(A)if C else schema.Optional(A):B for(A,B,C)in fields};B={**self.draft};C=connection_channel(self.draft)
		if C in CHANNELS:B['channel']=C
		if advanced and section is not None:D={B:A.pop(B)for B in advanced};A[schema.Optional('advanced')]=section(schema.Schema(D),{'collapsed':True});B['advanced']={A:self.draft[A]for A in advanced}
		return self.add_suggested_values_to_schema(schema.Schema(A),B)
	def update_draft(self,user_input,fields,advanced=()):
		B={**user_input,**user_input.get('advanced',{})};A={A:deepcopy(B.get(A,self.draft[A]if section is not None and A in advanced and'advanced'not in user_input else DEFAULTS[A]))for A in fields}
		if'broker_port'in A and isinstance(A['broker_port'],float)and A['broker_port'].is_integer():A['broker_port']=int(A['broker_port'])
		self.draft=normalize_settings({**self.draft,**A})
	def update_channel(self,user_input):
		B=user_input.get('channel')
		if B not in CHANNELS:raise SettingsError('channel','invalid_mode')
		A={**self.draft}
		for C in('name','lan_enabled','lan_url'):
			if C in user_input:A[C]=user_input[C]
		A['transport_mode']='anonymous';A.update(CHANNELS[B])
		if A['transport_mode']=='anonymous'and not A['pairing_key']:A['pairing_key']=secrets.token_hex(32)
		self.draft=normalize_settings(A);return B
	async def async_step_exposure(self,user_input=None):
		B={}
		if user_input is not None:
			try:self.update_draft(user_input,EXPOSURE_FIELDS,EXPOSURE_ADVANCED)
			except SettingsError as A:B['base'if section is not None and A.field in EXPOSURE_ADVANCED else A.field]=A.code
			else:return await(self.async_step_review()if self.is_options else self.async_step_security())
		fields=[('exposure_mode',choice(['whitelist','automatic'],'exposure_mode'),True),('domains',selector.SelectSelector(selector.SelectSelectorConfig(options=sorted(CATEGORIES),multiple=True,translation_key='domains')),True),('include_areas',selector.AreaSelector({'multiple':True}),False),('include_devices',devices(),False),('include_entities',entities(),False),('exclude_areas',selector.AreaSelector({'multiple':True}),False),('exclude_devices',devices(),False),('exclude_entities',entities(),False),('include_auxiliary',selector.BooleanSelector(),True)];return self.async_show_form(step_id='exposure',data_schema=self.form_schema(fields,EXPOSURE_ADVANCED),errors=B)
	async def async_step_security(self,user_input=None):
		B={}
		if user_input is not None:
			try:self.update_draft(user_input,SECURITY_FIELDS,SECURITY_ADVANCED)
			except SettingsError as A:B['base'if section is not None and A.field in SECURITY_ADVANCED else A.field]=A.code
			else:return await self.async_step_review()
		return self.async_show_form(step_id='security',data_schema=self.form_schema([('allow_sensitive',selector.BooleanSelector(),True),('read_only_devices',devices(),False),('read_only_entities',entities(),False)],SECURITY_ADVANCED),errors=B)
	async def async_step_review(self,user_input=None):
		A=select_entities(self.draft,collect_candidates(self.hass));B={}
		if user_input is not None:
			C=user_input.get('action','save')
			if C=='edit_exposure':return await self.async_step_exposure()
			if C=='edit_security':return await self.async_step_security()
			if C=='edit_connection':return await(self.async_step_connection()if self.is_options else self.async_step_user())
			if C=='edit_more'and self.is_options:return await self.async_step_init()
			if C!='save':B['base']='invalid_mode'
			elif len(A)>MAX_ENTITIES:B['base']='too_many_entities'
			elif not A and user_input.get('confirm_empty')is not True:B['base']='empty_confirmation_required'
			else:
				D=normalize_settings(self.draft)
				if self.is_options:return self.async_create_entry(title='',data={A:B for(A,B)in D.items()if A not in('name','instance_id')})
				return self.async_create_entry(title=D['name'],data=D)
		elif len(A)>MAX_ENTITIES:B['base']='too_many_entities'
		fields={schema.Required('action',default='save'):choice(['save','edit_exposure','edit_security','edit_connection']+(['edit_more']if self.is_options else[]),'review_action')}
		if not A:fields[schema.Required('confirm_empty',default=False)]=selector.BooleanSelector()
		E='\n'.join(f"- {A['name']} (`{A['entity_id']}`)"for A in A[:20]);F=sum(A['entity_id'].split('.',1)[0]in('lock','alarm_control_panel','siren')and not A['read_only']for A in A)if self.draft['allow_sensitive']else 0;return self.async_show_form(step_id='review',data_schema=schema.Schema(fields),errors=B,description_placeholders={'name':self.draft['name'],'connection':{'emqx':'1 · EMQX','mosquitto':'2 · Mosquitto','hcloud':'HCloud'}.get(connection_channel(self.draft),'MQTT'),'entity_count':str(len(A)),'device_count':str(len({A['device_id']or A['entity_id']for A in A})),'readonly_count':str(sum(A['read_only']for A in A)),'sensitive_count':str(F),'sample':E or'-'})
class HCloudConfigFlow(PolicyForms,config_entries.ConfigFlow,domain=DOMAIN):
	VERSION=1
	@staticmethod
	@callback
	def async_get_options_flow(config_entry):return HCloudOptionsFlow()
	async def async_step_user(self,user_input=None):
		if not supports_home_assistant(__version__):return self.async_abort(reason='unsupported_ha_version',description_placeholders={'minimum':MINIMUM_HA_VERSION,'installed':__version__})
		if self._async_current_entries():return self.async_abort(reason='single_instance_allowed')
		if self.draft is None:self.draft=normalize_settings({'transport_mode':'anonymous','instance_id':secrets.token_hex(12),'pairing_key':secrets.token_hex(32),**CHANNELS[DEFAULT_CHANNEL]})
		A={}
		if user_input is not None:
			try:self.update_channel(user_input)
			except SettingsError as B:A[B.field]=B.code
			else:await self.async_set_unique_id(self.draft['instance_id']);self._abort_if_unique_id_configured();return await self.async_step_exposure()
		return self.async_show_form(step_id='user',data_schema=self.form_schema([('name',selector.TextSelector(),True),('channel',channel_selector(),True)]),errors=A)
class HCloudOptionsFlow(PolicyForms,config_entries.OptionsFlow):
	is_options=True
	if not hasattr(config_entries.OptionsFlow,'config_entry'):
		@property
		def config_entry(self):return self.hass.config_entries.async_get_entry(self.handler)
	async def async_step_init(self,user_input=None):
		if self.draft is None:self.draft=normalize_settings({**self.config_entry.data,**self.config_entry.options})
		return self.async_show_menu(step_id='init',menu_options=['management','pairing','connection','exposure','security','advanced','review'])
	async def async_step_management(self,user_input=None):
		if user_input is not None:return await self.async_step_init()
		return self.async_show_form(step_id='management',data_schema=schema.Schema({}))
	async def async_step_advanced(self,user_input=None):return self.async_show_menu(step_id='advanced',menu_options=['device','remote','pairing_security','init'])
	async def async_step_pairing(self,user_input=None):
		A=normalize_settings({**self.config_entry.data,**self.config_entry.options})
		if A['transport_mode']!='anonymous':return self.async_show_form(step_id='pairing',errors={'base':'pairing_requires_anonymous'})
		B={}
		if user_input is None:user_input={'client_id':A['clients'][0]}
		if user_input is not None:
			C=user_input.get('client_id')
			if C not in A['clients']:B['client_id']='invalid_clients'
			else:from.pairing import async_pairing_url as D;self.pairing_url=await D(self.hass,self.config_entry,C);return await self.async_step_pairing_qr()
		return self.async_show_form(step_id='pairing',data_schema=schema.Schema({schema.Required('client_id',default=A['clients'][0]):selector.SelectSelector({'options':A['clients'],'mode':'dropdown'})}),errors=B)
	async def async_step_pairing_qr(self,user_input=None):
		if user_input is not None:return await self.async_step_init()
		return self.async_show_form(step_id='pairing_qr',data_schema=schema.Schema({}),description_placeholders={'qr_url':self.pairing_url})
	async def async_step_connection(self,user_input=None):
		A={}
		if user_input is not None:
			try:self.update_channel(user_input)
			except SettingsError as B:A[B.field]=B.code
			else:return await self.async_step_review()
		return self.async_show_form(step_id='connection',data_schema=self.form_schema([('channel',channel_selector(),True),('lan_enabled',selector.BooleanSelector(),False),('lan_url',selector.TextSelector(),False)]),errors=A)
	async def async_step_pairing_security(self,user_input=None):
		A={}
		if self.draft['transport_mode']!='anonymous':A['base']='pairing_requires_anonymous'
		elif user_input is not None:
			if user_input.get('confirm_rotation')is not True:A['confirm_rotation']='rotation_confirmation_required'
			else:self.draft=normalize_settings({**self.draft,'pairing_key':secrets.token_hex(32)});return await self.async_step_review()
		return self.async_show_form(step_id='pairing_security',data_schema=schema.Schema({schema.Required('confirm_rotation',default=False):selector.BooleanSelector()}),errors=A)
	async def async_step_device(self,user_input=None):
		B={}
		if user_input is not None:
			A=user_input.get('device_id')
			if not isinstance(A,str)or not device_registry.async_get(self.hass).async_get(A):B['device_id']='device_missing'
			else:self.device_id=A;return await self.async_step_device_type()
		return self.async_show_form(step_id='device',data_schema=schema.Schema({schema.Required('device_id'):devices(multiple=False)}),errors=B)
	async def async_step_device_type(self,user_input=None):
		B={};C=self.draft['device_types'].get(self.device_id,'auto')
		if user_input is not None:
			A=user_input.get('device_type')
			if A not in('auto',*DEVICE_TYPES):B['device_type']='invalid_device_type'
			else:
				if A=='auto':self.draft['device_types'].pop(self.device_id,None)
				else:self.draft['device_types'][self.device_id]=A
				return await self.async_step_review()
		return self.async_show_form(step_id='device_type',data_schema=schema.Schema({schema.Required('device_type',default=C):choice(['auto',*DEVICE_TYPES],'device_type')}),errors=B)
	async def async_step_remote(self,user_input=None):
		B={}
		if user_input is not None:
			A=user_input.get('entity_id')
			if not isinstance(A,str)or not A.startswith('remote.')or not(self.hass.states.get(A)or entity_registry.async_get(self.hass).async_get(A)):B['entity_id']='entity_missing'
			else:self.entity_id=A;return await self.async_step_remote_commands()
		return self.async_show_form(step_id='remote',data_schema=schema.Schema({schema.Required('entity_id'):entities('remote',multiple=False)}),errors=B)
	async def async_step_remote_commands(self,user_input=None):
		B={}
		if user_input is not None:
			C=user_input.get('commands',[]);A=deepcopy(self.draft)
			if C:A['remote_commands'][self.entity_id]=C
			else:A['remote_commands'].pop(self.entity_id,None)
			try:self.draft=normalize_settings(A)
			except SettingsError as D:B['commands']=D.code
			else:return await self.async_step_review()
		E=schema.Schema({schema.Optional('commands'):selector.TextSelector({'multiple':True})});return self.async_show_form(step_id='remote_commands',data_schema=self.add_suggested_values_to_schema(E,{'commands':self.draft['remote_commands'].get(self.entity_id,[])}),errors=B,description_placeholders={'entity_id':self.entity_id})
