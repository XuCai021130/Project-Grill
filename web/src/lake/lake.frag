// 窗外的湖、天色和桌面。三个时段用同一套算法，只换 S，所以能连续过渡。
precision highp float;
uniform vec2 R;            // 画布大小（页面像素）
uniform float P,T,S,E;     // 每页面像素对应的画布像素；时间；时段 0 白天 1 黄昏 2 夜间；桌沿位置
uniform vec4 K;            // 杯口 x,y；灯 x,y
uniform vec2 F;            // 两根窗框的 x
uniform float V;           // 1：左上角有标题，背后铺一层薄云；0：没有
uniform vec2 H;            // 水平线在窗户高度里的位置；水波轻重（读报告时放轻）

float h1(float n){return fract(sin(n*12.9898)*43758.5453);}
float h2(vec2 p){vec3 q=fract(vec3(p.xyx)*.1031);q+=dot(q,q.yzx+33.33);return fract((q.x+q.y)*q.z);}
float n1(float x){float i=floor(x),f=x-i;f=f*f*(3.-2.*f);return mix(h1(i),h1(i+1.),f);}
uniform sampler2D N;      // 256×256 随机数表
float n2(vec2 p){vec2 i=floor(p),f=p-i;f=f*f*(3.-2.*f);return texture2D(N,(i+f+.5)/256.).r;}
float fbm(vec2 p){float a=.5,s=0.;for(int i=0;i<5;i++){s+=a*n2(p);p=mat2(1.6,1.2,-1.2,1.6)*p+7.3;a*=.5;}return s;}
float f1(float x){return .52*n1(x)+.27*n1(x*2.1+4.)+.13*n1(x*4.3+9.)+.06*n1(x*9.1+2.)+.03*n1(x*19.);}
vec3 pal(vec3 a,vec3 b,vec3 c){return S<1.?mix(a,b,S):mix(b,c,S-1.);}
float pf(float a,float b,float c){return S<1.?mix(a,b,S):mix(b,c,S-1.);}
#define C(r,g,b) (vec3(r,g,b)/255.)

bool slim(){return R.x<1.2*E;}                                  // 手机：日月挪到右边，让开标题和窗框
vec2 inside(vec2 p){return H.x>.6?p:vec2(min(p.x,.3*R.x/E),min(p.y,H.x-.066));}   // 水平线抬高后天空变矮，日月往下收，别跑出窗户
vec2 sunPos(){vec2 a=slim()?vec2(.30,.27):vec2(.02,.47),b=vec2(slim()?.30:.17,.178);return inside(S<1.?mix(a,b,S):vec2(b.x,b.y-.45*(S-1.)));}
vec2 moonPos(){return inside(vec2(slim()?.30:.12,(slim()?.25:.44)-.25*(2.-S)));}

vec3 sky(vec2 q){
  float y=max(q.y,0.);
  vec3 a=pal(C(241,241,232),C(255,205,142),C(46,76,96)),
       b=pal(C(222,232,230),C(240,150,104),C(27,51,74)),
       c=pal(C(182,207,215),C(142,98,124),C(13,28,49)),
       d=pal(C(141,178,195),C(48,60,96),C(6,13,28));
  vec3 k=mix(a,b,smoothstep(0.,.17,y));k=mix(k,c,smoothstep(.12,.40,y));k=mix(k,d,smoothstep(.34,.68,y));
  // 云：压扁的噪声，黄昏时下缘被照亮
  float n=fbm(vec2(q.x*1.5+T*.006,y*7.+.4*fbm(vec2(q.x*3.,y*4.))));
  float cl=smoothstep(.50,.80,n)*smoothstep(.05,.22,y)*(1.-smoothstep(.5,.72,y));
  k=mix(k,pal(C(250,250,246),C(255,170,122),C(38,60,84)),cl*pf(.62,.62,.38));
  // 太阳、月亮
  vec2 s=sunPos();float r=length(q-s),v=1.-smoothstep(1.02,1.3,S);
  k+=v*(pal(C(255,250,235),C(255,150,70),C(0,0,0))*(exp(-r*pf(3.6,4.6,5.))*pf(.17,.42,0.)));
  k=mix(k,pal(C(255,253,244),C(255,240,205),C(255,150,90)),v*pf(.80,1.,0.)*(1.-smoothstep(pf(.012,.031,.031),pf(.062,.034,.034),r)));
  float mv=smoothstep(1.55,2.,S);vec2 m=moonPos();float mr=length(q-m);
  k+=mv*C(150,180,210)*exp(-mr*9.)*.30;
  k=mix(k,C(246,240,220)*(.90+.1*n2(q*70.)),mv*(1.-smoothstep(.0215,.0235,mr)));
  // 星
  vec2 g=q*46.,id=floor(g);float h=h2(id);vec2 o=vec2(h2(id+3.),h2(id+8.))*.7+.15;
  k+=mv*step(.86,h)*smoothstep(.055,0.,length(g-id-o))*(.25+.75*h2(id+5.))*smoothstep(.16,.45,y);
  return k;
}
float hill(int i,float x){
  if(i==0)return .100+.135*f1(x*1.25+11.3)-.03;
  if(i==1)return .040+.150*f1(x*1.7+3.1)+.060*smoothstep(.3,1.3,x)-.035;
  if(i==2)return -.012+.115*f1(x*2.1+27.7)+.110*smoothstep(-.35,-1.25,x)+.035*smoothstep(.55,1.2,x);
  float m=smoothstep(-.42,-.70,x)+.85*smoothstep(.62,.86,x);     // 近处伸进湖里的两片岸
  return m*(.026+.034*f1(x*5.+1.7)+.012*n1(x*62.)+.006*n1(x*150.))-.004*(1.-m);
}
vec3 land(vec2 q,float px){
  vec4 H=q.y>.30?vec4(-1.):vec4(hill(0,q.x),hill(1,q.x),hill(2,q.x),hill(3,q.x));
  float d0=q.y+px,first=H.w>d0?3.:H.z>d0?2.:H.y>d0?1.:H.x>d0?0.:-1.;   // 最前面、完全挡住视线的那座山，它后面的都不用算
  vec3 k=first<0.?sky(q):vec3(0);
  if(q.y>.30)return k;
  vec2 s=sunPos();
  vec3 fog=pal(C(236,239,232),C(247,170,118),C(44,72,92));
  float w=exp(-abs(q.x-s.x)*2.6)*(1.-smoothstep(1.,1.5,S))*smoothstep(.4,1.,S);
  for(int i=0;i<4;i++){
    float f=float(i),h=i==0?H.x:i==1?H.y:i==2?H.z:H.w;
    if(f<first||h<q.y-px)continue;
    vec3 c=i==0?pal(C(184,203,207),C(196,128,118),C(33,57,77)):i==1?pal(C(143,171,177),C(142,90,102),C(23,42,60)):i==2?pal(C(97,131,134),C(84,60,80),C(14,28,42)):pal(C(52,82,78),C(40,32,46),C(7,15,24));
    c+=w*C(120,60,20)*(1.-f*.27);
    c*=.94+.12*fbm(q*vec2(16.,34.)*(1.+f*.6));                    // 山上一点深浅
    float mist=exp(-max(q.y,0.)*(17.+f*13.))*pf(.95,.62,.60)*(1.-f*.17);
    mist*=.70+.55*fbm(vec2(q.x*2.6-T*.012+f*5.,q.y*9.));
    c=mix(c,fog,clamp(mist,0.,1.));
    k=mix(k,c,smoothstep(-px,px,h-q.y));
  }
  return k;
}
// 对岸的灯：返回灯本身和水里拖长的倒影
vec3 lights(vec2 q,float n){
  float on=smoothstep(.75,2.,S);if(on<=0.)return vec3(0);
  vec3 k=vec3(0);
  for(int i=0;i<15;i++){
    float f=float(i),x=-1.25+f*.178+.13*(h1(f+3.)-.5),b=.35+.65*h1(f*3.+1.),y=.007+.018*h1(f+9.);
    vec3 c=mix(C(255,176,92),C(255,226,170),h1(f*7.));
    if(q.y>=0.){float r=length((q-vec2(x,y))*vec2(1.,1.));k+=c*b*(.0000105/(r*r+.0000075)*.5+exp(-r*75.)*.20);}
    else{float d=-q.y,dx=q.x-x+n*.012*(.3+d*8.);k+=c*b*exp(-abs(dx)*max(90.,230.-380.*d))*exp(-d*(6.+5.*h1(f)))*(.25+.75*smoothstep(-.35,.45,n))*.62;}
  }
  return k*on;
}
vec3 water(vec2 q,float px){
  float d=-q.y,z=1./(d+.022);
  vec2 w=vec2(q.x*z,z*3.2);
  float a=n2(vec2(w.x*1.7+T*.10,w.y*3.1+T*.45)),b=n2(vec2(w.x*4.3-T*.16,w.y*7.3-T*.6)),c=n2(vec2(w.x*10.+T*.2,w.y*15.+T*.9));
  float n=(a+.55*b+.28*c)-.915;n*=smoothstep(0.,.045,d)*H.y;
  vec2 r=vec2(q.x+n*.010,d*1.04+n*d*.62+.001);
  vec3 k=land(r,px+.004+d*.03);
  k=mix(pal(C(92,128,130),C(66,52,76),C(6,14,24)),k,pf(.80,.86,.84)-d*pf(.9,.75,.9));
  // 风吹过的亮带
  float br=smoothstep(.50,.78,fbm(vec2(q.x*1.6+T*.01,d*34.)))*smoothstep(.0,.03,d)*(1.-smoothstep(.10,.30,d));
  k=mix(k,pal(C(236,241,237),C(255,196,150),C(54,86,108)),br*pf(.42,.34,.26));
  // 日光、月光在水上碎开
  float wd=.022+d*.42,sp=smoothstep(pf(.60,.50,.55),.92,.55*b+.45*c+.22*a)*(1.-smoothstep(.34,.58,d));   // 近处波纹很大，碎光会糊成一团，收掉
  vec2 s=sunPos();float gx=q.x-s.x;
  k+=(1.-smoothstep(1.,1.35,S))*pal(C(255,252,240),C(255,178,96),C(0,0,0))*(exp(-gx*gx/(wd*wd))*(sp*pf(.55,1.15,0.)+pf(.03,.16,0.)));
  gx=q.x-moonPos().x;wd*=.62;
  k+=smoothstep(1.55,2.,S)*C(190,212,226)*exp(-gx*gx/(wd*wd))*(sp*.75+.05);
  k+=lights(q,n);
  return k;
}
vec3 wood(vec2 f,vec2 q){
  float D=1./(-q.y+.0001),X=q.x*D;                               // 桌面透视坐标
  float u=(f.y-E)/(R.y-E);
  float g=fbm(vec2(X*.9+3.,D*21.+.9*n2(vec2(X*1.4,D*3.)))),fi=n2(vec2(X*5.,D*190.));
  vec3 k=pal(C(112,84,64),C(84,52,38),C(48,33,25));
  k*=.70+.55*g+.10*(fi-.5);
  // 窗光落在桌面上：越靠窗越亮，窗框留下暗影
  vec3 sheen=pal(C(226,234,230),C(255,166,104),C(42,66,86));
  float fr=exp(-u*2.7)*pf(.50,.46,.34);
  for(int i=0;i<2;i++){float x=(i==0?F.x:F.y);x+=(x-.5*R.x)*u*.55;fr*=1.-.62*exp(-pow((f.x-x)/(13.+60.*u),2.));}
  fr*=.86+.28*g;
  k=mix(k,sheen,fr);
  float gx=(q.x-sunPos().x)/(.10+.12*u);
  k+=(1.-smoothstep(1.,1.3,S))*pal(C(255,250,238),C(255,150,72),C(0,0,0))*exp(-gx*gx)*exp(-u*2.2)*pf(.05,.36,0.);
  // 吊灯照出的一圈
  vec2 l=vec2((f.x-K.z)/(R.x*.30+120.),(u-.16)/.62);
  k+=smoothstep(.4,2.,S)*C(255,172,92)*exp(-dot(l,l))*pf(0.,.16,.42)*(.72+.5*g);
  k=mix(k,sheen*1.05,(1.-smoothstep(0.,2.2,f.y-E))*pf(.75,.75,.45));
  k*=1.-.20*u;
  return k;
}
void main(){
  vec2 f=vec2(gl_FragCoord.x,R.y*P-gl_FragCoord.y)/P;             // 页面坐标，左上角为原点
  vec2 q=vec2(f.x-.5*R.x,H.x*E-f.y)/E;float px=1./(E*P);
  vec3 k;
  if(f.y>E)k=wood(f,q);
  else{
    k=q.y>0.?land(q,px)+lights(q,0.):water(q,px);
    float line=exp(-abs(q.y)*190.);k=mix(k,pal(C(240,243,238),C(255,190,140),C(60,92,112)),line*pf(.34,.30,.26));
    vec2 tb=slim()?(f-vec2(105.,140.))/vec2(135.,70.):(f-vec2(R.x*.05+170.,118.))/vec2(330.,92.);float tk=V*exp(-dot(tb,tb));
    k=mix(k,pal(C(238,244,243),C(62,44,74),C(8,16,32)),tk*pf(.30,.66,.30));   // 标题背后的薄云
    // 咖啡的热气
    if(K.x>0.){float up=(K.y-f.y)/150.;if(up>0.&&up<1.3){
      float sx=(f.x-K.x)/26.+1.5*(n2(vec2(up*2.4-T*.33,3.))-.5)*(.4+up*1.6);
      float st=exp(-sx*sx*(1.7-up))*smoothstep(0.,.12,up)*smoothstep(1.25,.25,up)*(.35+.9*fbm(vec2(sx*.9,up*3.-T*.45)));
      k=mix(k,pal(C(255,255,255),C(255,226,200),C(232,214,190)),clamp(st*pf(.42,.34,.24),0.,1.));}}
    vec2 v=(f-.5*vec2(R.x,E))/vec2(R.x,E);k*=1.-pf(.10,.26,.30)*smoothstep(.18,.62,dot(v,v)*1.4);
  }
  k+=(h2(gl_FragCoord.xy+fract(T)*61.)-.5)*.018;                  // 极细颗粒，避免色带
  gl_FragColor=vec4(k,1);
}
