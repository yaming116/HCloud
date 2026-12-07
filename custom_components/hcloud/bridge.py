import asyncio
import base64
import copy
import hashlib
import hmac
import json
import logging
import math
import re
import time
import uuid
from collections import OrderedDict
from contextlib import asynccontextmanager
from contextvars import ContextVar
from datetime import datetime
from.capabilities import location_history_points,validated_control
from.history import ACTIVITY_LIMIT,HISTORY_RANGES,TEMPERATURE_TARGETS,activity_key,history_metrics,metric_unit,numeric_entity
IDENTIFIER=re.compile('^[a-zA-Z0-9_-]{1,64}$')
CLIENT_ROUTE=re.compile('^([a-zA-Z0-9_-]{1,64})\\.([a-f0-9]{32})$')
REQUEST_ID=re.compile('^[a-zA-Z0-9_-]{8,96}$')
ACTIVITY_CURSOR=re.compile('([A-Za-z0-9_-]{1,480})\\.([a-f0-9]{64})')
ACTIVITY_WINDOW_MAX_AGE=3600000
READ_QUERIES='device_logs','device_activity','location_history','weather_forecast','history'
LOCATION_HISTORY_WINDOW=7*86400000
CURRENT_REQUEST=ContextVar('hcloud_request',default=None)
CURRENT_TRANSPORT=ContextVar('hcloud_transport',default='mqtt')
_LOGGER=logging.getLogger(__name__)
def _log_operation(control,action,data):
	A=control['kind'];B={'action':action,'label':'更新内容'if A=='text'else control['label']}
	if control.get('sensitive')or control.get('secret'):return B
	if A=='temperature_range':C={'kind':A,'value':[data['target_temp_low'],data['target_temp_high']]}
	elif A in('range','boolean','select','color'):
		D=control['param'];value=data[D]
		if A=='select':value=value[:128]
		elif A=='color':value=list(value)
		C={'kind':A,'value':value}
	else:return B
	if A in('range','temperature_range'):
		E=control.get('unit')or''
		if A=='range'and D in('white','volume_level'):C['value']=value*100 if D=='volume_level'else value/255*100;E='%'
		if E:C['unit']=str(E)[:32]
	B['detail']=C;return B
class Bridge:
	def __init__(self,instance_id,clients,entities,call_service,publish,*,clock=None,codec=None,history=None,activity=None,forecast=None,local_publish=None,location_history=None,presence=None):
		if not IDENTIFIER.fullmatch(instance_id):raise ValueError('invalid_instance_id')
		if not clients or any(not IDENTIFIER.fullmatch(client)for client in clients):raise ValueError('invalid_clients')
		self.base=f"hcloud/v1/{instance_id}";self.clients=set(clients);self.entities=entities;self.call_service=call_service;self.publish=publish;self.local_publish=local_publish;self.clock=clock or(lambda:int(time.time()*1000));self.session=uuid.uuid4().hex;self.revision=0;self.cache=OrderedDict();self.lock=asyncio.Lock();self.last_request={};self.last_consumed={};self.last_prune=self.clock();self.device_locks={};self.inflight={};self.handlers=set();self.closed=False;self.codec=codec;self.published_entities=None;self.force_full=False;self.history=history;self.activity=activity;self.forecast=forecast;self.location_history=location_history;self.forecast_busy=set();self.execution_logs=[];self.logs_since=self.clock();self.history_busy=False;self.activity_cursor_key=uuid.uuid4().bytes;self.integration_version='';self.presence=presence
	async def snapshot(self):
		async with self.lock:await self._broadcast_locked();return self._snapshot()
	def _snapshot(self):return{'version':1,'session':self.session,'revision':self.revision,'generated_at':self.clock(),'updates':True,'entities':copy.deepcopy(self.published_entities)}
	async def _sync(self,request,received,decoded,client):
		F=time.monotonic()
		async with self.lock:
			G=time.monotonic();B=self.presence.register(client,CURRENT_TRANSPORT.get(),request)if self.presence else None;H,I=await self._broadcast_locked();C=request.get('known_revision');D=request.get('session')==self.session and type(C)is int and C==self.revision;J=time.monotonic();payload={'unchanged':True,'revision':self.revision}if D else{'snapshot':self._snapshot()};E=time.monotonic();timing={'decode_ms':round((decoded-received)*1000,2),'publish_lock_ms':round((G-F)*1000,2),'collect_ms':H,'broadcast_ms':I,'snapshot_ms':round((E-J)*1000,2),'total_ms':round((E-received)*1000,2)};_LOGGER.debug('HCloud timing sync request_id=%s unchanged=%s timing=%s',request['request_id'],D,timing);A={}
			if self.presence:
				from.presence import SERVER_CAPABILITIES as K;A['server_capabilities']=dict(K)
				if'client_info'in request:A['negotiated_capabilities']=self.presence.records[client,CURRENT_TRANSPORT.get()]['negotiated'].copy()
				if B:A['viewing']=B
			return self._result(request['request_id'],'ok',availability=self.availability(),timing=timing,**A,**payload)
	async def broadcast(self,*,full=False,timing=None,request_ids=()):
		A=time.monotonic()
		async with self.lock:await self._broadcast_locked(full=full,timing={**(timing or{}),'publish_lock_ms':round((time.monotonic()-A)*1000,2)},request_ids=request_ids)
	async def _broadcast_locked(self,*,full=False,timing=None,request_ids=()):
		A=time.monotonic();entities=self.entities();B={A['entity_id']:A for A in self.published_entities or[]};C={A['entity_id']:A for A in entities};D={key for(key,entity)in C.items()if B.get(key)!=entity};E=[key for key in B if key not in C];full=full or self.force_full
		if self.published_entities is not None and not full and not D and not E:return round((time.monotonic()-A)*1000,2),0
		entities=copy.deepcopy(entities);F=time.monotonic();G=round((F-A)*1000,2);H=self.revision+1;payload={'version':1,'session':self.session,'revision':H,'generated_at':self.clock(),'timing':{**(timing or{}),'collect_ms':G},'request_ids':list(request_ids)[:32]}
		if full or self.published_entities is None:payload.update(entities=entities,updates=True);suffix,retain='snapshot',True
		else:payload.update(base_revision=self.revision,entities=[entity for entity in entities if entity['entity_id']in D],removed=E);suffix,retain='updates',False
		self.revision=H
		try:await self._publish(suffix,payload,retain)
		except BaseException:self.force_full=True;raise
		self.published_entities,self.force_full=entities,False;return G,round((time.monotonic()-F)*1000,2)
	def availability(self,online=True):return{'version':1,'session':self.session,'online':online,'generated_at':self.clock(),'expires_in':90000,'revision':self.revision,'integration_version':self.integration_version}
	async def heartbeat(self,online=True,**metadata):await self._publish('availability',{**self.availability(online),**metadata},True)
	def encode_mqtt(self,suffix,payload):
		if not self.codec:
			raw=json.dumps(payload,ensure_ascii=False,allow_nan=False,separators=(',',':'))
			if len(raw.encode())>2*1024*1024:raise ValueError('message_too_large')
			return raw
		snapshot=payload if suffix in('snapshot','updates')else payload.get('snapshot')if suffix.startswith('result/')else None;entities=snapshot.get('entities')if snapshot else None;A=bool(entities)and not any(any(control.get('secret')for control in entity.get('controls',()))for entity in entities);B=snapshot is None and suffix.startswith('result/')and'trajectory'in payload;return self.codec.seal(f"{self.base}/{suffix}",payload,compress=A or B)
	async def _publish(self,suffix,payload,retain=False):
		B=time.monotonic();topic=f"{self.base}/{suffix}"
		if self.local_publish:self.local_publish(suffix,payload)
		if self.presence and not self.closed and suffix in('snapshot','updates')and not self.presence.cloud_streaming:return
		raw=self.encode_mqtt(suffix,payload);A=time.monotonic();C=0 if suffix=='availability'and payload.get('online')is True else 1;await self.publish(topic,raw,C,retain);_LOGGER.debug('HCloud timing publish topic=%s request_id=%s revision=%s bytes=%s encode_ms=%.2f dispatch_ms=%.2f',suffix,payload.get('request_id',''),payload.get('revision',''),len(raw.encode())if isinstance(raw,str)else len(raw),(A-B)*1000,(time.monotonic()-A)*1000)
	async def handle(self,topic,raw,*,retain=False,open_frame=None,reply=None):
		received=time.monotonic()
		if self.closed:return
		D=f"{self.base}/command/";client=topic[len(D):]if topic.startswith(D)else'';E=CLIENT_ROUTE.fullmatch(client)if self.codec else None;I=client in self.clients or E and E[1]in self.clients
		if not I or retain or not isinstance(raw,(str,bytes))or len(raw)>(32768 if self.codec else 16384):return
		try:
			request=open_frame(topic,raw)if open_frame else self.codec.open(topic,raw)if self.codec else json.loads(raw)
			if not isinstance(request,dict):return
			if isinstance(raw,str)and len(raw.encode())>(32768 if self.codec else 16384):return
			F=json.dumps(request,ensure_ascii=False,allow_nan=False,sort_keys=True,separators=(',',':')).encode()
			if len(F)>16384:return
			request_id=request.get('request_id')
			if not isinstance(request_id,str)or not REQUEST_ID.fullmatch(request_id):return
		except(ValueError,UnicodeError,RecursionError):return
		fingerprint=hashlib.sha256(F).hexdigest();decoded=time.monotonic();G=asyncio.current_task();self.handlers.add(G);J=CURRENT_TRANSPORT.set('lan'if reply is not None else'mqtt')
		try:
			now=self.clock()
			if now-self.last_prune>=60000:self.last_prune=now;self.last_request={B:A for(B,A)in self.last_request.items()if now-A<100};self.last_consumed={B:A for(B,A)in self.last_consumed.items()if now-A[2]<60000}
			while self.cache and next(iter(self.cache.values()))[0]<now-60000:self.cache.popitem(last=False)
			key=(client,request_id,CURRENT_TRANSPORT.get())if request.get('op')in('sync','view_renew','view_leave')else(client,request_id);B=self.cache.get(key)
			if B and B[1]!=fingerprint:A=self._result(request_id,'error','request_id_conflict')
			elif B and B[2]is not None:
				A=B[2]
				if request.get('op')=='sync'and A['status']=='ok':
					H=A.get('snapshot',A)
					if now>=request['expires_at']:A=self._result(request_id,'error','expired_or_invalid_command')
					elif H['revision']!=self.revision or self.entities()!=self.published_entities:A=self._result(request_id,'error','read_result_changed')
					elif'snapshot'in A:A={**A,'snapshot':{**H,'entities':self.published_entities}}
			else:
				C=self.inflight.get(key)
				if C and C[0]!=fingerprint:A=self._result(request_id,'error','request_id_conflict')
				else:
					if not C:K=asyncio.create_task(self._execute_and_cache(request,client,key,fingerprint,received,decoded));C=self.inflight[key]=fingerprint,K
					A=await asyncio.shield(C[1])
			if A is not None and not self.closed:
				if reply is not None:reply(f"result/{client}",A)
				else:await self._publish(f"result/{client}",A)
				_LOGGER.debug('HCloud timing receipt transport=%s request_id=%s','lan'if reply is not None else'mqtt',request_id)
		finally:CURRENT_TRANSPORT.reset(J);self.handlers.discard(G)
	async def _execute_and_cache(self,request,client,key,fingerprint,received,decoded):
		try:
			entity=next((A for A in self.entities()if A['entity_id']==request.get('entity_id')),None)if request.get('op')=='control'else None;operation={};A=await self._execute(request,client,self.clock(),received,decoded,operation)
			if A is not None:
				if entity and request.get('session')==self.session:self.execution_logs.append({'id':uuid.uuid4().hex,'at':A['generated_at'],'entity_id':entity['entity_id'],'action':'','label':'设备操作',**operation,'status':A['status'],'error':A.get('error','')});del self.execution_logs[:-500]
				B=A
				if'snapshot'in A:B={**A,'snapshot':{A:B for(A,B)in A['snapshot'].items()if A!='entities'}}
				elif request.get('op')in READ_QUERIES:B=None
				self.cache[key]=self.clock(),fingerprint,B;self.cache.move_to_end(key)
				while len(self.cache)>1024:self.cache.popitem(last=False)
			return A
		finally:self.inflight.pop(key,None)
	async def drain(self):
		A=self.handlers|{A[1]for A in self.inflight.values()};A.discard(asyncio.current_task())
		if A:await asyncio.gather(*A,return_exceptions=True)
	@asynccontextmanager
	async def _device_lock(self,device):
		A=self.device_locks.setdefault(device,[asyncio.Lock(),0]);A[1]+=1
		try:
			async with A[0]:yield
		finally:
			A[1]-=1
			if A[1]==0:self.device_locks.pop(device,None)
	def _validate_time(self,request,now):
		A,B=request.get('issued_at'),request.get('expires_at')
		if not isinstance(A,int)or isinstance(A,bool)or not isinstance(B,int)or isinstance(B,bool)or A>now+5000 or B<=now or B<=A or B-A>30000:raise ValueError('expired_or_invalid_command')
	def _rate_limit(self,key,now):
		if key in self.last_request and now-self.last_request[key]<100:raise ValueError('rate_limited')
		self.last_request[key]=now
	def _result(self,request_id,status,error=None,**extra):
		A={'version':1,'session':self.session,'request_id':request_id,'status':status,'generated_at':self.clock(),**extra}
		if error:A['error']=error
		return A
	async def _execute(self,request,client,now,received,decoded,operation):
		request_id=request['request_id'];D=received
		try:
			if self.closed:return None
			if type(request.get('version'))is not int or request['version']!=1:raise ValueError('unsupported_version')
			self._validate_time(request,now);C=request.get('sequence',0)
			if'sequence'in request and(type(C)is not int or not 0<C<=9007199254740991):raise ValueError('invalid_sequence')
			if request.get('op')=='sync':self._rate_limit((client,'sync'),now);return await self._sync(request,received,decoded,client)
			if request.get('session')!=self.session:raise ValueError('session_changed')
			if request.get('op')in('view_renew','view_leave')and self.presence:H=self.presence.update(client,CURRENT_TRANSPORT.get(),request,leave=request['op']=='view_leave');return self._result(request_id,'ok',viewing=H,revision=self.revision,needs_sync=request.get('known_revision')!=self.revision)
			if request.get('op')=='weather_forecast':return await self._forecast(request,client,now)
			if request.get('op')=='location_history':return self._location_history(request,client,now)
			if request.get('op')in('device_logs','history','device_activity'):return await self._query(request,client,now)
			if request.get('op')!='control':raise ValueError('unsupported_operation')
			A=request.get('entity_id');entity=next((B for B in self.entities()if B['entity_id']==A),None)
			if entity is None:raise ValueError('entity_not_exposed')
			device=entity.get('device_id')or A
			async with self._device_lock(device):
				if self.closed:return None
				now=self.clock();self._validate_time(request,now);entity=next((B for B in self.entities()if B['entity_id']==A),None)
				if entity is None or(entity.get('device_id')or A)!=device:raise ValueError('entity_not_exposed')
				action=request.get('action')
				if not isinstance(action,str):raise ValueError('action_not_allowed')
				data=request.get('data',{});control=validated_control(entity,action,data,confirmed=request.get('confirmed')is True);operation.update(_log_operation(control,action,data));key=client,device;E=request['issued_at'],C;B=self.last_consumed.get(key)
				if B and E<=B[:2]:return self._result(request_id,'error','stale_command',last_issued_at=B[0],last_sequence=B[1],last_consumed_at=B[2])
				self._rate_limit(key,now);self.last_consumed[key]=*E,now;F=time.monotonic();error=None;I=CURRENT_REQUEST.set(request_id)
				try:await asyncio.wait_for(self.call_service(entity['domain'],action,A,data),timeout=10)
				except TimeoutError:error='service_timeout'
				except Exception:error='service_failed'
				finally:CURRENT_REQUEST.reset(I)
				G=time.monotonic();extra={'entity_id':A,'consumed_at':now,'timing':{'decode_ms':round((decoded-received)*1000,2),'queue_ms':round((F-D)*1000,2),'service_ms':round((G-F)*1000,2),'total_ms':round((G-D)*1000,2)}};_LOGGER.debug('HCloud timing control request_id=%s entity_id=%s timing=%s',request_id,A,extra['timing'])
				if error:return self._result(request_id,'error',error,**extra)
				return self._result(request_id,'ok',message='service_completed',**extra)
		except ValueError as J:return self._result(request_id,'error',str(J))
		except TimeoutError:return self._result(request_id,'error','service_timeout')
		except Exception:return self._result(request_id,'error','service_failed')
	async def _forecast(self,request,client,now):
		D,A=request.get('entity_id'),request.get('forecast_type');entity=next((A for A in self.entities()if A['entity_id']==D),None)
		if entity is None or entity['domain']!='weather':raise ValueError('entity_not_exposed')
		if A not in('daily','hourly','twice_daily'):raise ValueError('invalid_forecast_type')
		if not entity['available']:raise ValueError('weather_unavailable')
		if not self.forecast:raise ValueError('forecast_unsupported')
		self._rate_limit((client,'weather_forecast',A),now);key=D,A
		if key in self.forecast_busy or len(self.forecast_busy)>=2:raise ValueError('rate_limited')
		self.forecast_busy.add(key)
		try:raw=await asyncio.wait_for(self.forecast(entity,A),timeout=10)
		finally:self.forecast_busy.discard(key)
		E=next((A for A in self.entities()if A['entity_id']==D),None)
		if E is None or self.closed:raise ValueError('entity_not_exposed')
		I=entity.get('attributes',{}).get('temperature_unit','°C')
		if not E['available']or E.get('attributes',{}).get('temperature_unit','°C')!=I:raise ValueError('weather_unavailable')
		if not isinstance(raw,list):raise ValueError('forecast_failed')
		F={}
		for B in raw[:512]:
			if not isinstance(B,dict):continue
			try:
				J=datetime.fromisoformat(B['datetime'].replace('Z','+00:00'))
				if J.tzinfo is None:continue
				C=int(J.timestamp()*1000)
			except(KeyError,TypeError,ValueError,AttributeError,OverflowError):continue
			L=now-(36*3600000 if A!='hourly'else 3600000)
			if C<L or C>now+16*86400000 or C in F:continue
			if A=='twice_daily'and type(B.get('is_daytime'))is not bool:continue
			K=B.get('condition');G={'at':C,'condition':K[:64]if isinstance(K,str)else''}
			if A=='twice_daily':G['is_daytime']=B['is_daytime']
			for key in('temperature','templow','precipitation_probability','precipitation','apparent_temperature','wind_speed','wind_gust_speed','humidity'):
				value=B.get(key)
				if type(value)in(int,float)and math.isfinite(value)and(key not in('precipitation_probability','humidity')or 0<=value<=100)and(key not in('precipitation','wind_speed','wind_gust_speed')or value>=0):G[key]=value
			F[C]=G
		H=E.get('attributes',{});return self._result(request['request_id'],'ok',forecast={'entity_id':D,'type':A,'temperature_unit':str(I)[:32],**{key:H[key]for key in('precipitation_unit','wind_speed_unit','time_zone')if isinstance(H.get(key),str)and len(H[key])<=64},'points':[F[A]for A in sorted(F)][:{'daily':7,'hourly':24,'twice_daily':14}[A]]})
	def _location_history(self,request,client,now):
		start,end=request.get('start'),request.get('end')
		if type(start)is not int or type(end)is not int or not 0<start<=end<=now+5000 or end-start>LOCATION_HISTORY_WINDOW or start<now-LOCATION_HISTORY_WINDOW-30000:raise ValueError('invalid_history_range')
		A=request.get('entity_id');entity=next((B for B in self.entities()if B['entity_id']==A),None)
		if not entity or entity['domain']not in('person','device_tracker'):raise ValueError('entity_not_exposed')
		if not entity['available']or'latitude'not in entity['attributes']:raise ValueError('entity_unavailable')
		if self.location_history is None:raise ValueError('unsupported_operation')
		self._rate_limit((client,'location_history'),now);B=location_history_points(self.location_history(A),start,min(end,now));return self._result(request['request_id'],'ok',trajectory={'entity_id':A,'start':start,'end':end,'points':B})
	async def _query(self,request,client,now):
		B,A=request['op'],request.get('entity_id');entities=self.entities();entity=next((B for B in entities if B['entity_id']==A),None)
		if entity is None:raise ValueError('entity_not_exposed')
		self._rate_limit((client,B),now)
		if B=='device_logs':device=entity.get('device_id')or A;D={A['entity_id']for A in entities if(A.get('device_id')or A['entity_id'])==device};E=[A.copy()for A in reversed(self.execution_logs)if A['entity_id']in D][:100];return self._result(request['request_id'],'ok',logs=E,since=self.logs_since,entity_id=A,scope='hcloud_session')
		hours=request.get('hours')
		if type(hours)is not int or hours not in HISTORY_RANGES:raise ValueError('invalid_history_range')
		if B=='device_activity':return await self._activity(request,entity,entities,now,hours)
		if not numeric_entity(entity):raise ValueError('history_not_numeric')
		if not self.history:raise ValueError('recorder_unavailable')
		if self.history_busy:raise ValueError('rate_limited')
		start=now-hours*3600000;self.history_busy=True
		try:F=await asyncio.wait_for(self.history(entity,start,now),timeout=10)
		finally:self.history_busy=False
		C=next((B for B in self.entities()if B['entity_id']==A),None)
		if C is None or self.closed:raise ValueError('entity_not_exposed')
		if C.get('attributes',{}).get('unit_of_measurement','')!=entity.get('attributes',{}).get('unit_of_measurement',''):raise ValueError('history_failed')
		return self._result(request['request_id'],'ok',entity_id=A,history={'entity_id':A,'start':start,'end':now,'points':F,'unit':entity.get('attributes',{}).get('unit_of_measurement',''),'source':'recorder'})
	def _activity_cursor_tag(self,scope,payload):return hmac.new(self.activity_cursor_key,json.dumps(scope,separators=(',',':')).encode()+b'.'+payload.encode(),'sha256').hexdigest()
	def _activity_cursor(self,scope,row):payload=base64.urlsafe_b64encode(json.dumps(activity_key(row)).encode()).decode().rstrip('=');return f"{payload}.{self._activity_cursor_tag(scope,payload)}"
	def _activity_boundary(self,scope,cursor,start,end):
		A=ACTIVITY_CURSOR.fullmatch(cursor)if isinstance(cursor,str)and len(cursor)<=545 else None
		if A:
			payload,C=A.groups()
			if hmac.compare_digest(C,self._activity_cursor_tag(scope,payload)):
				B,D=json.loads(base64.urlsafe_b64decode(payload+'='*(-len(payload)%4)))
				if start<=B<=end:return B,D
		raise ValueError('invalid_activity_page')
	async def _activity(self,request,entity,entities,now,hours):
		def device_key(value):return value.get('device_id')or value['entity_id']
		device=device_key(entity);A={A['entity_id']:A for A in entities if device_key(A)==device};B,E=request.get('metric_entity_id'),request.get('metric');D,K=None,None;F=request.get('temperature_comparison',False)
		if type(F)is not bool:raise ValueError('history_not_numeric')
		if B is not None or E is not None:
			if not isinstance(B,str)or B not in A:raise ValueError('entity_not_exposed')
			L=list(history_metrics(A[B]));D=next((A for A in L if A[0]==E),None)
			if D is None:raise ValueError('history_not_numeric')
		if F:
			if not D or E!='current_temperature'or A[B]['domain']not in('climate','water_heater'):raise ValueError('history_not_numeric')
			K=[A for A in L if A[0]in TEMPERATURE_TARGETS]
		G='source'in request;C,end=request.get('source','all'),request.get('window_end',now)
		if C not in('all','recorder','hcloud')or type(end)is not int or not now-ACTIVITY_WINDOW_MAX_AGE<=end<=now or not G and('cursor'in request or'window_end'in request):raise ValueError('invalid_activity_page')
		start=end-hours*3600000;scope=[entity['entity_id'],sorted(A),C,start,end,B,E,F];H=self._activity_boundary(scope,request['cursor'],start,end)if'cursor'in request else None;M={'companions':K}if F else{}
		if G:M['page']=C,H
		history,N,status=None,[],'unavailable'
		if self.activity:
			if self.history_busy:raise ValueError('rate_limited')
			self.history_busy=True
			try:history,N=await asyncio.wait_for(self.activity(list(A.values()),B,D,start,end,**M),timeout=10);status='ok'
			except ValueError as P:status='unavailable'if str(P)=='recorder_unavailable'else'failed'
			except TimeoutError:status='failed'
			finally:self.history_busy=False
		I={A['entity_id']:A for A in self.entities()if device_key(A)==device}
		if self.closed or not A.keys()<=I.keys()or G and A.keys()!=I.keys():raise ValueError('entity_not_exposed')
		if history is not None and metric_unit(D,I[B]['attributes'])!=history['unit']:raise ValueError('history_failed')
		if H is not None and C!='hcloud'and status=='failed':raise ValueError('history_failed')
		Q=[{**row,'source':'hcloud'}for row in self.execution_logs if C!='recorder'and row['entity_id']in A and start<=row['at']<=end and(H is None or activity_key(row)<H)];J=sorted([*N,*Q],key=activity_key,reverse=True);O={}
		if G:R=len(J)>ACTIVITY_LIMIT and(C=='hcloud'or status!='failed');O['next_cursor']=self._activity_cursor(scope,J[ACTIVITY_LIMIT-1])if R else None
		return self._result(request['request_id'],'ok',entity_id=entity['entity_id'],start=start,end=end,since=self.logs_since,history=history,logs=J[:ACTIVITY_LIMIT],recorder_status=status,**O)
