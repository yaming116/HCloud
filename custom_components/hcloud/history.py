import json
import math
from collections import deque
from datetime import datetime,timezone
from functools import partial
from pathlib import Path
from types import SimpleNamespace
HISTORY_RANGES={1,24,168}
HISTORY_LIMIT=400
ACTIVITY_LIMIT=100
METRICS=json.loads(Path(__file__).with_name('history_metrics.json').read_text(encoding='utf-8'))
LIGHT_FIELDS={A[0]for A in METRICS['light']}
TEMPERATURE_TARGETS={'temperature','target_temp_low','target_temp_high'}
UNAVAILABLE={'unavailable','unknown'}
STATES=set('\non off idle playing paused standby buffering heat cool heat_cool auto dry fan_only\nopen closed opening closing locked unlocked locking unlocking jammed cleaning docked returning\ndisarmed armed_home armed_away armed_night armed_vacation armed_custom_bypass pending triggered\narming disarming humidifying dehumidifying mowing error ready running finished recording streaming\nelectric gas heat_pump high_demand eco performance\n'.split())
ENUM_ATTRIBUTES={'climate':{'hvac_action':('运行状态',{'off','idle','heating','cooling','drying','fan','preheating','defrosting'}),'fan_mode':('风速模式',{'on','off','auto','low','medium','high','top','middle','focus','diffuse','quiet','on_low','on_high','auto_low','auto_high'}),'swing_mode':('垂直扫风',{'off','on','auto','vertical','horizontal','both','1','2','3'}),'swing_horizontal_mode':('水平扫风',{'off','on','auto','horizontal','rangefull'}),'preset_mode':('预设模式',{'none','eco','away','boost','comfort','home','sleep','activity'})},'fan':{'direction':('转向',{'forward','reverse'}),'preset_mode':('预设模式',set())},'humidifier':{'mode':('工作模式',set())},'water_heater':{'operation_mode':('工作模式',{'off','on','electric','gas','heat_pump','high_demand','eco','performance','auto'})}}
ENUM_OPTIONS={'climate':{'fan_mode':'fan_modes','swing_mode':'swing_modes','swing_horizontal_mode':'swing_horizontal_modes','preset_mode':'preset_modes'},'fan':{'preset_mode':'preset_modes'},'humidifier':{'mode':'available_modes'},'water_heater':{'operation_mode':'operation_list'}}
BOOLEAN_ATTRIBUTES={'fan':{'oscillating':'摇头'},'media_player':{'is_volume_muted':'静音'}}
def allowed_option(value,attrs,options_key,fallback=()):A=attrs.get(options_key,fallback);return isinstance(value,str)and value.isprintable()and len(value.encode('utf-16-le'))<=128 and isinstance(A,(tuple,list,set))and value in A
def activity_key(row):return row['at'],row['id']
def numeric_entity(entity):
	if entity.get('domain')not in('sensor','number','input_number'):return False
	attrs=entity.get('attributes',{});return bool(attrs.get('unit_of_measurement')or attrs.get('state_class')or numeric_value(entity.get('state'))is not None)
def numeric_value(value):
	if isinstance(value,bool)or not isinstance(value,(str,float,int)):return None
	try:A=float(value);return A if math.isfinite(A)else None
	except(TypeError,ValueError,OverflowError):return None
def history_metrics(entity):
	attrs=entity.get('attributes',{});C=entity['domain']
	if numeric_entity(entity):yield('state','数值','@unit_of_measurement',1,C!='sensor')
	A={A.get('param')for A in entity.get('controls',())}
	if'temperature'in A:A.add('target_temperature')
	if any(A.get('kind')=='temperature_range'for A in entity.get('controls',())):A.add('target_temperature_range')
	for(D,E,unit,*F)in METRICS.get(C,()):
		G,B=F or(1,False)
		if D in attrs or isinstance(B,str)and B in A:yield(D,E,unit,G,bool(B))
def metric_unit(metric,attrs,fallback=''):
	unit=metric[2]
	if unit.startswith('@'):value=attrs.get(unit[1:],fallback);return value[:64]if isinstance(value,str)else fallback
	return unit
def metric_value(metric,state,unit):
	if state.state in UNAVAILABLE:return None
	A,C,D,E,C=metric;fallback=unit if D=='@temperature_unit'and state.entity_id.split('.')[0]in('climate','water_heater')else''
	if metric_unit(metric,state.attributes,fallback)!=unit:return None
	if state.state=='off'and A in('brightness','percentage'):return 0
	F=state.state if A=='state'else state.attributes.get(A);value=numeric_value(F)
	if value is None:return None
	B=value*E
	if not math.isfinite(B):return None
	return round(B)if A in('brightness','volume_level')else B
def observed_changes(entity,metrics,previous,state):
	C=entity['domain'];attrs=state.attributes;A=[];D=state.state;E=previous.state
	if D!=E:
		H={'climate':'hvac_modes','water_heater':'operation_list'}.get(C)
		if D in UNAVAILABLE:A.append({'label':'设备状态','value':D})
		elif C in('scene','button','input_button')and E not in UNAVAILABLE:A.append({'label':'触发','value':None})
		elif C not in('sensor','number','input_number','input_text','text','select','input_select')and(D in STATES or allowed_option(D,attrs,H)):J=E in STATES|UNAVAILABLE or allowed_option(E,previous.attributes,H);A.append({'label':'工作状态'if C=='climate'else'设备状态','value':D,**({'before':E}if J else{})})
		elif E in UNAVAILABLE:A.append({'label':'设备状态','value':'available'})
		elif C in('select','input_select'):
			if allowed_option(D,attrs,'options'):A.append({'label':'选项','value':D,**({'before':E}if allowed_option(E,previous.attributes,'options')else{})})
			else:A.append({'label':'选项已变更','value':None})
		elif C in('text','input_text')and attrs.get('mode')!='password':A.append({'label':'内容已更新','value':None})
	if D in UNAVAILABLE or E in UNAVAILABLE:return A
	for metric in metrics:
		if not metric[4]:continue
		unit=metric_unit(metric,entity['attributes']);B=metric_value(metric,previous,unit);value=metric_value(metric,state,unit)
		if value is not None and value!=B:A.append({'label':metric[1],'value':value,'unit':unit,**({'before':B}if B is not None else{})})
	for(F,(G,I))in ENUM_ATTRIBUTES.get(C,{}).items():
		B,value=previous.attributes.get(F),attrs.get(F);options_key=ENUM_OPTIONS.get(C,{}).get(F)
		if value!=B and allowed_option(value,attrs,options_key,I):A.append({'label':G,'value':value,**({'before':B}if allowed_option(B,previous.attributes,options_key,I)else{})})
	for(F,G)in BOOLEAN_ATTRIBUTES.get(C,{}).items():
		B,value=previous.attributes.get(F),attrs.get(F)
		if type(value)is bool and value!=B:A.append({'label':G,'value':value,**({'before':B}if type(B)is bool else{})})
	return A
def sample_points(points,start,end):
	if len(points)<=HISTORY_LIMIT:return points
	D=HISTORY_LIMIT//7;E={}
	for F in points:L=min(D-1,max(0,int((F['at']-start)/(end-start)*D)));E.setdefault(L,[]).append(F)
	G=[]
	for A in E.values():
		C=[i for(i,p)in enumerate(A)if p['value']is not None];B={0,len(A)-1}
		if C:B.update((min(C,key=lambda i:A[i]['value']),max(C,key=lambda i:A[i]['value'])))
		H=sorted(B)
		for(I,J)in zip(H,H[1:]):
			if A[I]['value']is not None and A[J]['value']is not None:
				K=next((i for i in range(I+1,J)if A[i]['value']is None),None)
				if K is not None:B.add(K)
		G.extend(A[i]for i in sorted(B))
	return sorted(G,key=lambda p:p['at'])
async def _read_recorder(hass,ids,start,end,project):
	from homeassistant.components.recorder import get_instance as A;from homeassistant.components.recorder.history import get_significant_states as B
	if'recorder'not in hass.config.components:raise ValueError('recorder_unavailable')
	C=partial(B,hass,datetime.fromtimestamp(start/1000,timezone.utc),datetime.fromtimestamp(end/1000,timezone.utc),entity_ids=ids,include_start_time_state=True,significant_changes_only=False,minimal_response=False,no_attributes=False)
	try:return await A(hass).async_add_executor_job(lambda:project(C()))
	except Exception as D:raise ValueError('history_failed')from D
async def recorder_history(hass,entity,start,end):
	def read(rows):
		states=rows.get(entity['entity_id'],[]);points={};unit=entity.get('attributes',{}).get('unit_of_measurement','')
		for state in states:
			A=max(start,int(state.last_updated.timestamp()*1000))
			if A>end:continue
			value=numeric_value(state.state)
			if state.attributes.get('unit_of_measurement','')!=unit:value=None
			points[A]={'at':A,'value':value}
		return sample_points([points[A]for A in sorted(points)],start,end)
	return await _read_recorder(hass,[entity['entity_id']],start,end,read)
def _light_states(entity_id,states,samples):
	rows={state.last_updated.timestamp():(state,None)for state in states}
	for B in samples:C=B[0];rows[C]=rows.get(C,(None,))[0],B
	A=None
	for(C,(E,B))in sorted(rows.items()):
		if B is not None:
			H,D,attrs,F=B;A=(D,attrs)if D is not None else None
			if A is None:yield(C,None,True);continue
		else:
			D,attrs,F=E.state,{},False
			if A is not None and A[0]==D:attrs=A[1]
			else:A=None
		G={**(E.attributes if E is not None else{}),**attrs};yield(C,SimpleNamespace(entity_id=entity_id,state=D,attributes=G),F)
async def recorder_activity(hass,members,selected,metric,start,end,*,light_samples=None,companions=None,page=None):
	J,K=page or('all',None);L=ACTIVITY_LIMIT+(page is not None)
	if J=='hcloud':
		members=[entity for entity in members if entity['entity_id']==selected]
		if not members:
			if'recorder'not in hass.config.components:raise ValueError('recorder_unavailable')
			return None,[]
	def read(rows):
		F,B=[],None
		for(U,entity)in enumerate(sorted(members,key=lambda v:v['entity_id'])):
			entity_id=entity['entity_id'];metrics=list(history_metrics(entity));G=selected==entity_id and metric is not None;C=[metric,*(companions or())]if G else[];M=[metric_unit(A,entity['attributes'])for A in C];points=[{}for A in C];N=deque(maxlen=L);previous=None;O=None;H=0;states=rows.get(entity_id,());D=entity['domain']=='light';samples=(light_samples or{}).get(entity_id,())if D else();V=_light_states(entity_id,states,samples)if D else((state.last_updated.timestamp(),state,False)for state in states);P=bool(D and(not samples or int(samples[0][0]*1000)>start))
			for(E,state,W)in V:
				A=int(E*1000)
				if A>end:continue
				H=H+1 if E==O else 0;O=E
				if G:
					if state is None and A>=start:P=True
					for(Q,unit,I)in zip(C,M,points):
						value=metric_value(Q,state,unit)if state is not None else None
						if not I or value!=next(reversed(I.values()))or A==end or companions and Q is metric and value is not None:I[max(start,A)]=value
				if J!='hcloud'and previous is not None and state is not None and A>=start and not W:
					R=f"ha:{U}:{round(E*1000000):020d}:{H:08d}"
					if K is None or(A,R)<K:
						S=observed_changes(entity,metrics,previous,state)
						if S:N.append({'id':R,'at':A,'entity_id':entity_id,'source':'recorder','changes':S})
				previous=state
			if G:
				T=[{'entity_id':entity_id,'metric':A[0],'start':start,'end':end,'unit':unit,'source':'recorder','step':A[4],'points':sample_points([{'at':A,'value':value}for(A,value)in sorted(B.items())],start,end)}for(A,unit,B)in zip(C,M,points)];B=T[0]
				if companions is not None:B['companions']=T[1:]
				if D and P:B['partial']=True
			F=sorted([*F,*N],key=activity_key,reverse=True)[:L]
		return B,F
	return await _read_recorder(hass,[v['entity_id']for v in members],start,end,read)
