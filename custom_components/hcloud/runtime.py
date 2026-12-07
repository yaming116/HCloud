import asyncio
import importlib
import json
import logging
import time
from collections import OrderedDict
from datetime import timedelta
from pathlib import Path
from.bridge import Bridge,CURRENT_REQUEST
from.lan_address import lan_endpoint
from.capabilities import CATEGORIES,entity_snapshot
from.history import recorder_activity,recorder_history
from.presence import ViewingPresence
from.settings import DEVICE_TYPES,MAX_ENTITIES,SHORTCUT_DOMAINS,SHORTCUT_ICONS,connection_channel,select_entities
_LOGGER=logging.getLogger(__name__)
STATE_BATCH_SECONDS=.02
ENUMS={'light':'LightEntityFeature','fan':'FanEntityFeature','climate':'ClimateEntityFeature','cover':'CoverEntityFeature','lock':'LockEntityFeature','vacuum':'VacuumEntityFeature','media_player':'MediaPlayerEntityFeature','water_heater':'WaterHeaterEntityFeature','humidifier':'HumidifierEntityFeature','alarm_control_panel':'AlarmControlPanelEntityFeature','siren':'SirenEntityFeature','valve':'ValveEntityFeature','lawn_mower':'LawnMowerEntityFeature'}
def installed_version():return json.loads(Path(__file__).with_name('manifest.json').read_text(encoding='utf-8'))['version']
def feature_names(domain,mask):
	A=ENUMS.get(domain)
	if not A or not isinstance(mask,int):return[]
	for B in(f"homeassistant.components.{domain}.const",f"homeassistant.components.{domain}"):
		try:C=getattr(importlib.import_module(B),A);return[A.name.lower()for A in C if A.value&mask]
		except(ImportError,AttributeError):continue
	return[]
def collect_candidates(hass):
	from homeassistant.helpers import area_registry as H,device_registry as I,entity_registry as J,floor_registry as K;L,M,N=J.async_get(hass),I.async_get(hass),H.async_get(hass);O=K.async_get(hass);G=[]
	for E in hass.states.async_all():
		entity_id=E.entity_id
		if entity_id.split('.',1)[0]not in CATEGORIES:continue
		A=L.async_get(entity_id)
		if A and A.platform=='hcloud'and A.unique_id.startswith('hcloud_diagnostic:'):continue
		B=M.async_get(A.device_id)if A and A.device_id else None;F=(A.area_id if A else None)or(B.area_id if B else None);D=N.async_get_area(F)if F else None;C=O.async_get_floor(D.floor_id)if D and D.floor_id else None;G.append({'entity_id':entity_id,'state':E.state,'attributes':dict(E.attributes),'name':E.attributes.get('friendly_name',entity_id),'device_id':B.id if B else None,'device_name':B.name_by_user or B.name if B else None,'environment_primary':bool(B and'hcloud_environment'in B.labels),'area_id':F,'area':D.name if D else None,'floor_id':C.floor_id if C else None,'floor':C.name if C else None,'floor_level':C.level if C else None,'disabled':bool(A and A.disabled_by or B and B.disabled_by),'hidden':bool(A and A.hidden_by),'entity_category':A.entity_category if A else None})
	return G
class HCloudRuntime:
	def __init__(self,hass,settings):
		self.hass=hass;self.settings=settings;self.closing=False;self.pending=None;self.dirty=False;self.unsubscribers=[];self.overflow=False;self.transport=None;self.lan=None;self.outbox=None;self.mqtt_task=None;self.context_requests=OrderedDict();self.dirty_since=None;self.dirty_requests=set();self.light_history=None;self.light_history_active=False;self.diagnostic_listeners=set();self.diagnostic_state=None;self.presence=ViewingPresence(changed=self.notify_diagnostics);A=None
		if settings['transport_mode']=='anonymous':from.crypto import FrameCodec as B;A=B(settings['pairing_key'])
		self.bridge=Bridge(settings['instance_id'],settings['clients'],self.entities,self.call_service,self.publish,codec=A,history=self.history,activity=self.activity,forecast=self.forecast,location_history=self.location_history,presence=self.presence)
	def notify_diagnostics(self):
		if self.closing:return
		if self.outbox and not self.presence.cloud_streaming:self.outbox.discard_state()
		A=self.mqtt_status,self.presence.cloud_active,bool(self.presence.legacy),self.lan.client_count if self.lan else 0,self.presence.profiles()
		if A!=self.diagnostic_state:
			self.diagnostic_state=A
			for B in tuple(self.diagnostic_listeners):
				try:B()
				except Exception:_LOGGER.exception('Could not update HCloud diagnostics')
	def allow_mqtt_frame(self,frame):return self.closing or frame[0].removeprefix(f"{self.bridge.base}/")not in('snapshot','updates')or self.presence.cloud_streaming
	@property
	def mqtt_status(self):
		if self.outbox:return self.outbox.status
		if self.transport:return'connected'if self.transport.connected else'retrying'
		from homeassistant.components import mqtt;return'connected'if'mqtt'in self.hass.data and mqtt.is_connected(self.hass)else'retrying'
	def location_history(self,entity_id):A=self.hass.states.get(entity_id);return A.attributes.get('hcloud_location_history')if A else None
	async def forecast(self,entity,kind):
		entity_id=entity['entity_id'];B=self.hass.states.get(entity_id);mask=B.attributes.get('supported_features')if B else None;C={'daily':1,'hourly':2,'twice_daily':4}.get(kind)
		if C is None:raise ValueError('invalid_forecast_type')
		if type(mask)is int and not mask&C or not self.hass.services.has_service('weather','get_forecasts'):raise ValueError('forecast_unsupported')
		A=await self.hass.services.async_call('weather','get_forecasts',{'entity_id':entity_id,'type':kind},blocking=True,return_response=True);A=A.get(entity_id)if isinstance(A,dict)else None
		if not isinstance(A,dict):raise ValueError('forecast_failed')
		forecast=A.get('forecast');return[]if forecast is None else forecast
	async def history(self,entity,start,end):return await recorder_history(self.hass,entity,start,end)
	async def activity(self,members,selected,metric,start,end,*,companions=None,page=None):A=self.light_history.samples((A['entity_id']for A in members),end)if self.light_history_active else None;return await recorder_activity(self.hass,members,selected,metric,start,end,light_samples=A,companions=companions,page=page)
	def _sync_light_history(self):from homeassistant.components.recorder import get_instance as B;selected=select_entities(self.settings,collect_candidates(self.hass));A=B(self.hass).entity_filter;self.light_history.sync([]if len(selected)>MAX_ENTITIES else[B for B in selected if A is None or A(B['entity_id'])])
	def entities(self):
		if self.closing:return[]
		selected=select_entities(self.settings,collect_candidates(self.hass))
		if len(selected)>MAX_ENTITIES:
			if not self.overflow:_LOGGER.error('HCloud exposure exceeds %s entities; restrict types, areas or devices. Exposure is blocked until the policy is narrowed',MAX_ENTITIES)
			self.overflow=True;return[]
		self.overflow=False;G={(domain,B)for(domain,A)in self.hass.services.async_services().items()for B in A};H={entity_id:A for(A,entity_id)in enumerate(self.settings['home_shortcuts'])};C=self.settings['home_shortcuts_mode'];I=set(self.settings['home_devices']);D=[]
		for A in selected:
			entity_id=A['entity_id'];domain=entity_id.split('.',1)[0];A.update({'features':feature_names(domain,A['attributes'].get('supported_features',0)),'temperature_unit':self.hass.config.units.temperature_unit});B=DEVICE_TYPES.get(self.settings['device_types'].get(A['device_id']))
			if B:A['category'],A['icon']=B
			entity=entity_snapshot(A,allow_sensitive=self.settings['allow_sensitive'],services=G,remote_commands=self.settings['remote_commands'].get(entity_id,[]))
			if B:entity['device_type']=self.settings['device_types'][A['device_id']]
			E=self.settings['remote_command_labels'].get(entity_id)
			if E:
				for F in entity['controls']:
					if F['action']=='send_command':F['option_labels']=E
			if A['read_only']:entity['controls']=[]
			if domain=='sensor'and A['environment_primary']:entity['environment_primary']=True
			if domain=='weather':entity['weather_primary']=entity_id==self.settings['weather_entity'];entity['attributes']['time_zone']=getattr(self.hass.config,'time_zone','')
			entity['show_in_home']=entity['device_id']in I
			if C!='automatic':entity['home_shortcut']=H.get(entity_id)if C=='manual'else None
			if domain in SHORTCUT_DOMAINS:J=A['attributes'].get('icon');entity['shortcut_icon']=self.settings['home_shortcut_icons'].get(entity_id)or next((A for(A,B)in SHORTCUT_ICONS.items()if B==J),entity['icon'])
			D.append(entity)
		return D
	async def call_service(self,domain,action,entity_id,data):
		from homeassistant.core import Context as D
		if domain=='remote'and action=='send_command':
			A=self.settings['remote_devices'].get(entity_id)
			if A:data={**data,'device':A}
		B=D();C=CURRENT_REQUEST.get()
		if C:
			self.context_requests[B.id]=C,time.monotonic()
			while len(self.context_requests)>128:self.context_requests.popitem(last=False)
		await self.hass.services.async_call(domain,action,{**data,'entity_id':entity_id},blocking=True,context=B)
	async def publish(self,topic,payload,qos,retain):
		if not self.allow_mqtt_frame((topic,payload,qos,retain)):return
		if self.outbox:
			if not self.closing and topic.removeprefix(f"{self.bridge.base}/")in('snapshot','updates','availability'):self.outbox.enqueue(topic,payload,qos,retain)
			else:await self.outbox.publish(topic,payload,qos,retain)
			return
		if self.transport:await self.transport.publish(topic,payload,qos,retain);return
		from homeassistant.components import mqtt;await mqtt.async_publish(self.hass,topic,payload,qos=qos,retain=retain)
	def availability_metadata(self):return{'lan_url':lan_endpoint(self.hass,self.settings)if self.lan else''}if self.bridge.codec else{}
	def mqtt_recovery_frames(self):
		A=self.bridge;B=[('availability',{**A.availability(),**self.availability_metadata()})]
		if self.presence.cloud_streaming or self.closing:B.insert(0,('snapshot',A._snapshot()))
		return[(f"{A.base}/{B}",A.encode_mqtt(B,payload),1,True)for(B,payload)in B]
	async def flush(self):
		try:
			while not self.closing:
				await asyncio.sleep(STATE_BATCH_SECONDS)
				if self.closing:return
				A,B=self.dirty_since,self.dirty_requests;self.dirty,self.dirty_since,self.dirty_requests=False,None,set();await self.bridge.broadcast(timing={'batch_ms':round((time.monotonic()-A)*1000,2)if A is not None else 0},request_ids=sorted(B))
				if not self.dirty:return
		except asyncio.CancelledError:return
		except Exception:self.dirty=True;_LOGGER.exception('Could not publish HCloud updates; retrying on heartbeat or next event')
		finally:self.pending=None
	async def announce_migration(self,updated):
		A=self.settings
		if self.closing or A['transport_mode']!='anonymous'or updated['transport_mode']!='anonymous'or A['pairing_key']!=updated['pairing_key']or A['client_url']==updated['client_url']:return
		B=self.bridge.clock()
		try:
			async with self.bridge.lock:await self.bridge._publish('migration',{'version':1,'active':True,'from':A['client_url'],'url':updated['client_url'],'issued_at':B,'expires_at':B+86400000},retain=True)
		except Exception:_LOGGER.warning('Could not announce MQTT server change; clients must scan the new QR code')
	async def async_start(self):
		from homeassistant.const import EVENT_HOMEASSISTANT_STOP as C,EVENT_STATE_CHANGED as B;from homeassistant.core import callback as A;from homeassistant.helpers import area_registry as D,device_registry as E,entity_registry as F,floor_registry as G;from homeassistant.helpers.event import async_track_time_interval as H;from homeassistant.helpers.start import async_at_started as I;self.bridge.integration_version=await self.hass.async_add_executor_job(installed_version)
		@A
		def start_light_history(_hass):self._sync_light_history();self.light_history_active=True
		@A
		def changed(event):
			if event.event_type==B:
				entity_id=event.data.get('entity_id','');C=event.data.get('new_state')or event.data.get('old_state')
				if C and C.attributes.get('hcloud_diagnostic')is True:return
				if entity_id.split('.',1)[0]not in self.settings['domains']:return
				D,E=event.data.get('old_state'),event.data.get('new_state')
				if self.light_history_active:
					if D is None or E is None:self._sync_light_history()
					if entity_id.startswith('light.'):self.light_history.record(entity_id,D,E)
			elif self.light_history_active:self._sync_light_history()
			if not self.closing:
				self.dirty=True
				if self.dirty_since is None:self.dirty_since=time.monotonic()
				F=event.context;A=self.context_requests.get(F.id)or self.context_requests.get(F.parent_id)
				if A and time.monotonic()-A[1]<30:self.dirty_requests.add(A[0])
				if self.pending is None:self.pending=self.hass.async_create_task(self.flush())
		async def message(msg):
			if not self.closing:await self.bridge.handle(msg.topic,msg.payload,retain=msg.retain)
		async def heartbeat(_now):
			if self.light_history_active:self.light_history.schedule_save()
			if self.dirty and self.pending is None and not self.closing:self.pending=self.hass.async_create_task(self.flush())
			async with self.bridge.lock:
				if not self.closing:
					try:await self.bridge.heartbeat(**self.availability_metadata())
					except Exception:_LOGGER.exception('Could not publish HCloud heartbeat')
			if not self.closing:
				self.notify_diagnostics()
				if self.mqtt_status=='connected':
					for(A,B)in self.presence.probes():
						try:await self.bridge._publish(f"result/{A}",{'version':1,'session':self.bridge.session,'generated_at':self.bridge.clock(),**B})
						except Exception:_LOGGER.debug('HCloud viewing probe could not be delivered')
		async def stop(_event):await self.async_stop()
		if self.settings['transport_mode']=='anonymous':
			from.transport import AnonymousTransport as J,MqttOutbox as K
			async def anonymous_message(topic,payload):
				if not self.closing:await self.bridge.handle(topic,payload)
			async def restore_retained():
				async with self.bridge.lock:
					if self.closing:return
					try:await self.bridge._broadcast_locked(full=True);await self.bridge.heartbeat(**self.availability_metadata())
					except Exception:self.dirty=True;_LOGGER.warning('Could not restore HCloud retained state after reconnect')
			def resubscribed():
				if not self.closing:
					if self.outbox:self.outbox.request_repair()
					else:self.hass.async_create_task(restore_retained())
			def make_transport():return J(self.hass,self.settings['broker_host'],self.settings['broker_port'],f"{self.bridge.base}/command/+",anonymous_message,websocket_path='/mqtt'if connection_channel(self.settings)=='hcloud'else None,on_resubscribed=resubscribed)
			if self.settings['lan_enabled']:from.lan import LocalHub as L;self.lan=L(self.bridge,self.settings['client_url'],changed=self.notify_diagnostics);self.bridge.local_publish=self.lan.publish;topic=f"{self.bridge.base}/migration";self.outbox=K(make_transport,self.mqtt_recovery_frames,(topic,self.bridge.codec.seal(topic,{'version':1,'active':False}),1,True),allow_frame=self.allow_mqtt_frame,changed=self.notify_diagnostics)
			else:self.transport=make_transport();await self.transport.async_start()
		else:from homeassistant.components import mqtt;self.unsubscribers.append(await mqtt.async_subscribe(self.hass,f"{self.bridge.base}/command/+",message,qos=1))
		if'recorder'in self.hass.config.components:from.light_history import LightHistory as M;self.light_history=M(self.hass);await self.light_history.load();self.unsubscribers.append(I(self.hass,start_light_history))
		for N in(B,F.EVENT_ENTITY_REGISTRY_UPDATED,E.EVENT_DEVICE_REGISTRY_UPDATED,D.EVENT_AREA_REGISTRY_UPDATED,G.EVENT_FLOOR_REGISTRY_UPDATED):self.unsubscribers.append(self.hass.bus.async_listen(N,changed))
		self.unsubscribers.append(H(self.hass,heartbeat,timedelta(seconds=30)));self.unsubscribers.append(self.hass.bus.async_listen(C,stop))
		async with self.bridge.lock:
			if not self.closing:
				if self.settings['transport_mode']=='anonymous'and self.outbox is None:await self.bridge._publish('migration',{'version':1,'active':False},retain=True)
				await self.bridge.heartbeat(**self.availability_metadata())
		if not self.closing:
			await self.bridge.broadcast(full=True)
			if self.outbox:self.mqtt_task=self.hass.async_create_background_task(self.outbox.run(),name='hcloud_mqtt_outbox')
	async def async_stop(self):
		if self.closing:return
		self.closing=True;self.bridge.closed=True
		if self.lan:await self.lan.stop()
		for A in self.unsubscribers:A()
		self.unsubscribers.clear()
		if self.light_history_active:self.light_history_active=False;await self.light_history.stop()
		if self.pending:
			self.pending.cancel()
			try:await self.pending
			except asyncio.CancelledError:pass
		await self.bridge.drain()
		if self.mqtt_task:self.mqtt_task.cancel();await asyncio.gather(self.mqtt_task,return_exceptions=True)
		try:await self.bridge.broadcast(full=True)
		except Exception:_LOGGER.warning('Could not clear HCloud retained snapshot while stopping')
		try:
			async with self.bridge.lock:await self.bridge.heartbeat(False,**self.availability_metadata())
		except Exception:_LOGGER.warning('Could not publish HCloud offline status while stopping')
		if self.transport:await self.transport.async_stop()
		if self.outbox:await self.outbox.stop()
