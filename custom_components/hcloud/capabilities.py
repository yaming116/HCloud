import math
LOCATION_DOMAINS={'person','device_tracker','zone'}
CATEGORIES={'light':'lighting','switch':'appliances','fan':'climate','climate':'climate','cover':'cover','lock':'security','vacuum':'cleaning','lawn_mower':'cleaning','media_player':'media','water_heater':'climate','humidifier':'climate','alarm_control_panel':'security','siren':'security','valve':'appliances','remote':'media','sensor':'sensors','binary_sensor':'sensors','weather':'sensors','scene':'scenes','script':'scenes','button':'appliances','input_button':'scenes','input_boolean':'appliances','number':'appliances','input_number':'appliances','select':'appliances','input_select':'appliances','text':'appliances','input_text':'appliances','automation':'scenes','event':'sensors','person':'locations','device_tracker':'locations','zone':'locations'}
ICONS={'light':'lightbulb','switch':'plug','fan':'fan','climate':'air-vent','cover':'blinds','lock':'lock-keyhole','vacuum':'bot','lawn_mower':'sprout','media_player':'tv','water_heater':'heater','humidifier':'droplets','alarm_control_panel':'shield-check','siren':'bell-ring','valve':'pipette','remote':'remote','sensor':'activity','binary_sensor':'scan-line','weather':'cloud-sun','scene':'sparkles','script':'play','button':'circle-play','input_button':'circle-play','number':'sliders-horizontal','input_number':'sliders-horizontal','select':'list-filter','input_select':'list-filter','text':'text','input_text':'text','input_boolean':'toggle-left','automation':'workflow','event':'radio','person':'map-pin','device_tracker':'map-pin','zone':'map-pin'}
SAFE_ATTRIBUTES={'unit_of_measurement','device_class','current_temperature','current_humidity','temperature','humidity','brightness','rgb_color','color_temp_kelvin','current_position','current_tilt_position','percentage','oscillating','direction','preset_mode','hvac_action','hvac_mode','fan_mode','swing_mode','swing_horizontal_mode','target_temp_low','target_temp_high','volume_level','is_volume_muted','media_title','source','sound_mode','battery_level','fan_speed','media_duration','media_position','repeat','shuffle','operation_mode','mode','min','max','step','code_format','pressure','pressure_unit','wind_speed','wind_speed_unit','attribution','temperature_unit','color_mode','supported_color_modes','hs_color','xy_color','rgbw_color','rgbww_color','min_color_temp_kelvin','max_color_temp_kelvin','effect','effect_list','suggested_display_precision','state_class'}
WEATHER_ATTRIBUTES={'apparent_temperature','dew_point','wind_gust_speed','wind_bearing','visibility','visibility_unit','uv_index','cloud_coverage','supported_features','precipitation_unit'}
def finite(value):return isinstance(value,(int,float))and not isinstance(value,bool)and math.isfinite(value)
def entity_snapshot(entity,*,allow_sensitive=False,services=None,remote_commands=()):
	domain=entity['entity_id'].split('.',1)[0];attrs=entity.get('attributes')or{};B=entity.get('state','unavailable');A=set(entity.get('features')or());H=[]
	def add(kind,action,label,**kwargs):
		if services is not None and(domain,action)not in services:return
		A=kwargs.get('sensitive',False)
		if A and not allow_sensitive:return
		H.append({'id':f"{action}:{kwargs.get('param',kind)}",'kind':kind,'action':action,'label':label,**kwargs})
	def button(action,label,feature=None,**kwargs):
		if not feature or feature in A:add('button',action,label,**kwargs)
	def select(action,label,param,options,value=None,**kwargs):
		if isinstance(options,(list,tuple))and options:add('select',action,label,param=param,options=[str(A)for A in options],value=value,**kwargs)
	def slider(action,label,param,value,minimum=0,maximum=100,step=1,**kwargs):
		if not finite(minimum)or not finite(maximum)or minimum>=maximum:return
		if not finite(step)or step<=0:return
		add('range',action,label,param=param,min=minimum,max=maximum,step=step,value=value if finite(value)else minimum,**kwargs)
	def power():
		if services is None or{(domain,'turn_on'),(domain,'turn_off')}<=services:H.append({'id':'power','kind':'toggle','action':'turn_on','off_action':'turn_off','label':'电源','value':B not in('off','unavailable','unknown')})
	if domain in('light','switch','input_boolean','automation','remote'):power()
	if domain=='light':
		C=set(attrs.get('supported_color_modes')or())
		if C&{'brightness','color_temp','rgb','rgbw','rgbww','hs','xy','white'}:J=attrs.get('brightness');slider('turn_on','亮度','brightness_pct',round(J/255*100)if finite(J)else None,0,100,unit='%')
		if C&{'color_temp'}:slider('turn_on','色温','color_temp_kelvin',attrs.get('color_temp_kelvin'),attrs.get('min_color_temp_kelvin',2000),attrs.get('max_color_temp_kelvin',6500),1,unit='K')
		if C&{'rgb','rgbw','rgbww','hs','xy'}:
			D=attrs.get('color_mode');D=D if D in C and D in{'rgb','rgbw','rgbww'}else next((value for value in('rgbww','rgbw','rgb')if value in C),'rgb');param=f"{D}_color";K={'rgb':3,'rgbw':4,'rgbww':5}[D];E=attrs.get(param)
			if not(isinstance(E,(list,tuple))and len(E)==K and all(finite(A)and 0<=A<=255 for A in E)):E=[255,255,255]+[0]*(K-3)
			add('color','turn_on','灯光颜色',param=param,value=list(E))
		if'white'in C:slider('turn_on','白光','white',attrs.get('brightness'),0,255)
		select('turn_on','灯效','effect',attrs.get('effect_list'),attrs.get('effect'))
	elif domain=='fan':
		if'turn_on'in A:button('turn_on','开启')
		if'turn_off'in A:button('turn_off','关闭')
		if'set_speed'in A:slider('set_percentage','风速','percentage',attrs.get('percentage'),0,100,attrs.get('percentage_step',1),unit='%')
		if'oscillate'in A:add('boolean','oscillate','摇头',param='oscillating',value=bool(attrs.get('oscillating')))
		if'direction'in A:select('set_direction','转向','direction',['forward','reverse'],attrs.get('direction'))
		if'preset_mode'in A:select('set_preset_mode','预设','preset_mode',attrs.get('preset_modes'),attrs.get('preset_mode'))
	elif domain=='climate':
		select('set_hvac_mode','工作模式','hvac_mode',attrs.get('hvac_modes'),B)
		if'target_temperature'in A:slider('set_temperature','目标温度','temperature',attrs.get('temperature'),attrs.get('min_temp',7),attrs.get('max_temp',35),attrs.get('target_temp_step',.5),unit=entity.get('temperature_unit','°C'))
		if'target_temperature_range'in A:
			minimum,maximum=attrs.get('min_temp',7),attrs.get('max_temp',35);step=attrs.get('target_temp_step',.5)
			if finite(minimum)and finite(maximum)and minimum<maximum and finite(step)and step>0:add('temperature_range','set_temperature','温度范围',min=minimum,max=maximum,step=step,value=[attrs.get('target_temp_low'),attrs.get('target_temp_high')],unit=entity.get('temperature_unit','°C'))
		for(feature,action,label,param,options)in(('fan_mode','set_fan_mode','风速','fan_mode','fan_modes'),('preset_mode','set_preset_mode','预设','preset_mode','preset_modes'),('swing_mode','set_swing_mode','垂直扫风','swing_mode','swing_modes'),('swing_horizontal_mode','set_swing_horizontal_mode','水平扫风','swing_horizontal_mode','swing_horizontal_modes')):
			if feature in A:select(action,label,param,attrs.get(options),attrs.get(param))
		if'target_humidity'in A:slider('set_humidity','目标湿度','humidity',attrs.get('humidity'),attrs.get('min_humidity',30),attrs.get('max_humidity',99),unit='%')
	elif domain in('cover','valve'):
		L='cover'if domain=='cover'else'valve'
		for(feature,label)in(('open','打开'),('stop','停止'),('close','关闭')):button(f"{feature}_{L}",label,feature)
		if'set_position'in A:slider(f"set_{L}_position",'开合度','position',attrs.get('current_position'),unit='%')
		if domain=='cover':
			for(feature,action,label)in(('open_tilt','open_cover_tilt','展开叶片'),('close_tilt','close_cover_tilt','闭合叶片'),('stop_tilt','stop_cover_tilt','停止叶片')):button(action,label,feature)
			if'set_tilt_position'in A:slider('set_cover_tilt_position','叶片角度','tilt_position',attrs.get('current_tilt_position'),unit='%')
	elif domain=='lock':
		for(action,label)in(('lock','上锁'),('unlock','解锁')):button(action,label,sensitive=True,requires_code=bool(attrs.get('code_format')))
		button('open','开门','open',sensitive=True,requires_code=bool(attrs.get('code_format')))
	elif domain in('vacuum','lawn_mower'):
		for(feature,action,label)in(('start','start','开始'),('pause','pause','暂停'),('stop','stop','停止'),('return_home','return_to_base','回充'),('clean_spot','clean_spot','定点清扫'),('locate','locate','寻找设备'),('dock','dock','返回基站'),('start_mowing','start_mowing','开始割草')):button(action,label,feature)
		if'fan_speed'in A:select('set_fan_speed','吸力','fan_speed',attrs.get('fan_speed_list'),attrs.get('fan_speed'))
	elif domain=='media_player':
		for(feature,action,label)in(('turn_on','turn_on','开启'),('turn_off','turn_off','关闭'),('play','media_play','播放'),('pause','media_pause','暂停'),('stop','media_stop','停止'),('previous_track','media_previous_track','上一首'),('next_track','media_next_track','下一首')):button(action,label,feature)
		if'volume_set'in A:slider('volume_set','音量','volume_level',attrs.get('volume_level'),0,1,.01)
		if'volume_mute'in A:add('boolean','volume_mute','静音',param='is_volume_muted',value=bool(attrs.get('is_volume_muted')))
		F,I=attrs.get('media_duration'),attrs.get('media_position')
		if'seek'in A and finite(F)and F>0 and finite(I)and 0<=I<=F:slider('media_seek','播放进度','seek_position',I,0,F,1,unit='s')
		if'repeat_set'in A:select('repeat_set','循环播放','repeat',['off','all','one'],attrs.get('repeat'))
		if'shuffle_set'in A:add('boolean','shuffle_set','随机播放',param='shuffle',value=attrs.get('shuffle')is True)
		for(feature,action,label,param,options)in(('select_source','select_source','输入源','source','source_list'),('select_sound_mode','select_sound_mode','音效','sound_mode','sound_mode_list')):
			if feature in A:select(action,label,param,attrs.get(options),attrs.get(param))
	elif domain=='water_heater':
		if'target_temperature'in A:slider('set_temperature','目标水温','temperature',attrs.get('temperature'),attrs.get('min_temp',30),attrs.get('max_temp',75),1,unit=entity.get('temperature_unit','°C'))
		if'operation_mode'in A:select('set_operation_mode','工作模式','operation_mode',attrs.get('operation_list'),attrs.get('operation_mode'))
		if'away_mode'in A:add('boolean','set_away_mode','离家模式',param='away_mode',value=attrs.get('away_mode')=='on')
		if'on_off'in A:power()
	elif domain=='humidifier':
		power();slider('set_humidity','目标湿度','humidity',attrs.get('humidity'),attrs.get('min_humidity',0),attrs.get('max_humidity',100),unit='%')
		if'modes'in A:select('set_mode','工作模式','mode',attrs.get('available_modes'),attrs.get('mode'))
	elif domain=='alarm_control_panel':
		M=bool(attrs.get('code_format'));button('alarm_disarm','撤防',sensitive=True,requires_code=M)
		for(feature,label)in(('arm_home','在家布防'),('arm_away','离家布防'),('arm_night','夜间布防'),('arm_vacation','假期布防'),('arm_custom_bypass','自定义布防')):button(f"alarm_{feature}",label,feature,sensitive=True,requires_code=M and attrs.get('code_arm_required',True))
	elif domain=='siren':
		button('turn_on','启动警笛','turn_on',sensitive=True);button('turn_off','关闭警笛','turn_off',sensitive=True)
		if'tones'in A:
			G=attrs.get('available_tones')
			if isinstance(G,dict):G=list(G.values())
			select('turn_on','提示音','tone',G,attrs.get('tone'),sensitive=True)
	elif domain in('scene','script','button','input_button'):button('press'if domain in('button','input_button')else'turn_on','执行'if domain in('scene','script')else'触发')
	elif domain in('number','input_number'):slider('set_value','数值','value',float(B)if _numeric(B)else None,attrs.get('min',0),attrs.get('max',100),attrs.get('step',1),unit=attrs.get('unit_of_measurement',''))
	elif domain in('select','input_select'):select('select_option','选项','option',attrs.get('options'),B)
	elif domain in('text','input_text'):minimum,maximum=attrs.get('min'),attrs.get('max');minimum=minimum if type(minimum)is int and minimum>=0 else 0;maximum=min(maximum,1024)if type(maximum)is int and maximum>=0 else 255;add('text','set_value','内容',param='value',min_length=minimum,max_length=maximum,pattern=attrs.get('pattern'),value=''if attrs.get('mode')=='password'else B,secret=attrs.get('mode')=='password')
	if domain=='remote'and remote_commands:select('send_command','遥控指令','command',list(remote_commands))
	N=''if domain in('text','input_text')and attrs.get('mode')=='password'else B;return{'entity_id':entity['entity_id'],'domain':domain,'name':entity.get('name')or attrs.get('friendly_name')or entity['entity_id'],'device_id':entity.get('device_id')or entity['entity_id'],'device_name':entity.get('device_name')or entity.get('name')or attrs.get('friendly_name')or entity['entity_id'],'area':entity.get('area')or'未分配','area_id':entity.get('area_id'),'floor_id':entity.get('floor_id'),'floor':entity.get('floor'),'floor_level':entity.get('floor_level'),'category':entity.get('category')or CATEGORIES.get(domain,'appliances'),'icon':entity.get('icon')or ICONS.get(domain,'box'),'state':N,'available':B!='unavailable'and(B!='unknown'or domain in('scene','button','input_button','event')),'attributes':{**{A:B for(A,B)in attrs.items()if A in SAFE_ATTRIBUTES or domain=='weather'and A in WEATHER_ATTRIBUTES},**location_attributes(domain,attrs),**({'temperature_unit':entity.get('temperature_unit','°C')}if domain in('climate','water_heater')else{})},'controls':H}
def location_attributes(domain,attrs):
	A,B=attrs.get('latitude'),attrs.get('longitude')
	if domain not in LOCATION_DOMAINS or not finite(A)or not finite(B)or abs(A)>90 or abs(B)>180:return{}
	C={'latitude':A,'longitude':B};D=attrs.get('radius')
	if domain=='zone'and finite(D)and 0<D<=100000:C['radius']=D
	if attrs.get('hcloud_location_simulated')is True:C['hcloud_location_simulated']=True
	return C
def location_history_points(history,start,end):
	if not isinstance(history,list):return[]
	C={}
	for A in history[-2000:]:
		if not isinstance(A,dict):continue
		B,D,E=A.get('at'),A.get('latitude'),A.get('longitude')
		if type(B)is int and start<=B<=end and finite(D)and finite(E)and abs(D)<=90 and abs(E)<=180:C[B]={'at':B,'latitude':D,'longitude':E}
	return[C[A]for A in sorted(C)[-200:]]
def _numeric(value):
	try:return finite(float(value))
	except(ValueError,TypeError):return False
def validate_action(entity,action,data,confirmed=False):validated_control(entity,action,data,confirmed);return data
def validated_control(entity,action,data,confirmed=False):
	if not entity['available']:raise ValueError('entity_unavailable')
	if not isinstance(data,dict)or len(data)>4:raise ValueError('invalid_data')
	for A in entity['controls']:
		if action not in(A['action'],A.get('off_action')):continue
		B=dict(data)
		if A.get('sensitive'):
			if not confirmed:continue
			C=B.pop('code',None)
			if A.get('requires_code')and(not isinstance(C,str)or not 1<=len(C)<=32):continue
			if C is not None and(not isinstance(C,str)or len(C)>32):continue
		kind=A['kind']
		if kind in('button','toggle')and not B:return A
		if kind=='temperature_range':
			D,E=B.get('target_temp_low'),B.get('target_temp_high')
			if set(B)=={'target_temp_low','target_temp_high'}and finite(D)and finite(E)and A['min']<=D<=E<=A['max']:return A
			continue
		if set(B)!={A.get('param')}:continue
		value=B[A['param']]
		if kind=='range'and finite(value)and A['min']<=value<=A['max']:return A
		if kind=='boolean'and isinstance(value,bool):return A
		if kind=='select'and value in A['options']:return A
		if kind=='color'and isinstance(value,list)and len(value)=={'rgb_color':3,'rgbw_color':4,'rgbww_color':5}.get(A['param'],0)and all(isinstance(A,int)and not isinstance(A,bool)and 0<=A<=255 for A in value):return A
		if kind=='text'and isinstance(value,str)and A['min_length']<=len(value)<=A['max_length']:return A
	raise ValueError('action_not_allowed')
