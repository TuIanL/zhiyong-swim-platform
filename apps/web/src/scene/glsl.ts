/** 两个场景共用的着色器片段 */
export const VERT = `#version 300 es
in vec2 p; void main(){ gl_Position=vec4(p,0.,1.); }`;

export const COMMON = `#version 300 es
precision highp float;
uniform vec2 uRes; uniform float uT; uniform vec3 uJ[JN];
out vec4 o;
float h21(vec2 p){ p=fract(p*vec2(123.34,456.21)); p+=dot(p,p+45.32); return fract(p.x*p.y); }
float vn(vec2 p){ vec2 i=floor(p),f=fract(p); f=f*f*(3.-2.*f);
  return mix(mix(h21(i),h21(i+vec2(1,0)),f.x),mix(h21(i+vec2(0,1)),h21(i+vec2(1,1)),f.x),f.y); }
float fbm(vec2 p){ return vn(p)*.55+vn(p*2.1+7.)*.3+vn(p*4.3+19.)*.15; }
// 池底焦散光网
float caus(vec2 uv,float t){ vec2 p=mod(uv*6.2832,6.2832)-250.; vec2 i=p; float c=1.;
  for(int n=0;n<4;n++){ float k=t*(1.-3.5/float(n+1));
    i=p+vec2(cos(k-i.x)+sin(k+i.y),sin(k-i.y)+cos(k+i.x));
    c+=1./length(vec2(p.x/(sin(i.x+k)/.005),p.y/(cos(i.y+k)/.005))); }
  c/=4.; c=1.17-pow(c,1.4); return clamp(pow(abs(c),8.),0.,1.); }
float smin(float a,float b,float k){ float h=max(k-abs(a-b),0.)/k; return min(a,b)-h*h*k*.25; }
float cap(vec3 p,vec3 a,vec3 b,float r1,float r2){ vec3 pa=p-a,ba=b-a; float h=clamp(dot(pa,ba)/dot(ba,ba),0.,1.);
  return length(pa-ba*h)-mix(r1,r2,h); }
float limb(vec3 p,vec3 a,vec3 b,float r1,float r2,float m){ vec3 pa=p-a,ba=b-a; float h=clamp(dot(pa,ba)/dot(ba,ba),0.,1.);
  return length(pa-ba*h)-(mix(r1,r2,h)+m*sin(3.1416*pow(h,.75))); }
// 泳者：b 为该泳者在关节数组中的起点
float torso(vec3 p,int b){
  vec3 sr=uJ[b+2],sl=uJ[b+6],hr=uJ[b+10],hl=uJ[b+14],n=uJ[b+1];
  vec3 c=(sr+sl)*.5;
  float d=limb(p,mix(sr,c,.42)-vec3(.05,0,0),mix(hr,(hr+hl)*.5,.2),.108,.092,.004);
  d=smin(d,limb(p,mix(sl,c,.42)-vec3(.05,0,0),mix(hl,(hr+hl)*.5,.2),.108,.092,.004),.09);
  d=smin(d,cap(p,sr,sl,.066,.066),.09);
  return smin(d,cap(p,c,uJ[b]-vec3(.05,0,0),.062,.056),.07); }
float arms(vec3 p,int b){ float d=9.;
  for(int s=0;s<2;s++){ int a=b+2+s*4;
    float e=limb(p,uJ[a],uJ[a+1],.06,.041,.009);
    e=smin(e,limb(p,uJ[a+1],uJ[a+2],.042,.026,.008),.03);
    vec3 hb=normalize(uJ[a+3]-uJ[a+2]); vec3 hz=normalize(vec3(0,.25,1)-hb*dot(hb,vec3(0,.25,1)))*.026; e=smin(e,min(cap(p,uJ[a+2],uJ[a+3]+hz*.6,.024,.013),cap(p,uJ[a+2],uJ[a+3]-hz*.6,.024,.013)),.035);
    d=min(d,e); } return d; }
float legs(vec3 p,int b){ float d=9.;
  for(int s=0;s<2;s++){ int a=b+10+s*4;
    float e=limb(p,uJ[a],uJ[a+1],.088,.052,.012);
    e=smin(e,limb(p,uJ[a+1],uJ[a+2],.052,.032,.017),.04);
    e=smin(e,cap(p,uJ[a+2],uJ[a+3],.034,.017),.04);
    d=min(d,e); } return d; }
float headd(vec3 p,int b){ vec3 q=p-uJ[b]; q.x/=1.16; return length(q)-.103; }
float body(vec3 p,int b){ float d=torso(p,b); d=smin(d,arms(p,b),.06); d=smin(d,legs(p,b),.06); return smin(d,headd(p,b),.025); }
vec3 bodyN(vec3 p,int b){ vec2 e=vec2(.004,-.004);
  return normalize(e.xyy*body(p+e.xyy,b)+e.yyx*body(p+e.yyx,b)+e.yxy*body(p+e.yxy,b)+e.xxx*body(p+e.xxx,b)); }
vec3 skin(vec3 p,int b,vec3 capc){
  vec3 c=vec3(.86,.53,.38);
  // 及膝泳裤
  float hipx=uJ[b+10].x; float l=legs(p,b);
  if(p.x<hipx+.07&&p.x>hipx-.3&&arms(p,b)>.012) c=vec3(.025,.06,.11);
  if(headd(p,b)<.006){ c=capc; vec3 q=p-uJ[b];
    if(q.y<-.028) c=vec3(.86,.53,.38);
    if(abs(q.y+.03)<.021&&q.x>-.07) c=vec3(.03,.05,.07); }
  return c; }
`;

export const TOP = COMMON.replaceAll('JN', '108') + `
uniform int uN; uniform vec4 uL[6]; // x 位置, 是否有人, 水花强度, 高亮
uniform float uUnit; // 每条泳道的像素高
const float LW=1.42;
vec3 capc(int i){ return i%3==0?vec3(1.,.8,.05):i%3==1?vec3(.95,.13,.09):vec3(.96,.97,.97); }
float wave(vec2 p){ return sin(p.x*2.1+uT*1.1+sin(p.y*1.7+uT*.6))*.5+sin(p.y*3.3-uT*1.3+p.x*.8)*.3+(fbm(p*1.5+uT*.25)-.5)*1.3; }
void main(){
  vec2 f=vec2(gl_FragCoord.x,uRes.y-gl_FragCoord.y);
  vec2 w=f/uUnit*LW; // x 向右, z 向下
  float W=uRes.x/uUnit*LW;
  vec2 e=vec2(.05,0.);
  float h0=wave(w); vec2 g=vec2(wave(w+e.xy)-h0,wave(w+e.yx)-h0)/.05;
  int li=int(clamp(floor(w.y/LW),0.,float(uN-1)));
  float lz=(float(li)+.5)*LW; vec4 L=uL[li];
  vec2 q=w+g*.02; // 折射后的池底
  // 池底
  vec2 tl=abs(fract(q/.17)-.5); float grout=smoothstep(.43,.49,max(tl.x,tl.y));
  vec3 fl=mix(vec3(.035,.60,.72),vec3(.02,.47,.61),fbm(q*.5+3.));
  fl*=1.+.07*(h21(floor(q/.17))-.5); fl=mix(fl,vec3(.16,.72,.80),grout*.22);
  float cz=abs(q.y-lz); float ln=step(cz,.12)*step(.75,q.x)*step(q.x,W-.75);
  ln=max(ln,step(cz,.36)*(step(abs(q.x-.8),.1)+step(abs(q.x-W+.8),.1)));
  fl=mix(fl,vec3(.012,.16,.25),ln*.8);
  // 泳者在池底的影子
  int b=li*18; float near=step(abs(w.x-L.x),1.9)*L.y;
  if(near>.5){ float sd=body(vec3(q.x-.22,-.1,q.y-.3),b); fl*=1.-.55*smoothstep(.16,-.05,sd); }
  float c1=caus(q*.36+vec2(uT*.01,0),uT*.42),c2=caus(q*.36+.012+vec2(uT*.01,0),uT*.42);
  fl+=vec3(c1,.5*(c1+c2),c2)*vec3(.35,.46,.42);
  // 泳道绳
  float rz=round(w.y/LW)*LW; float rope=step(.5,round(w.y/LW))*step(round(w.y/LW),float(uN)-.5);
  float zz=w.y-rz-sin(w.x*1.3+uT*.8+rz)*.018; float sh=q.y-rz-.16; fl*=1.-.4*rope*smoothstep(.09,.02,abs(sh));
  vec3 col=mix(fl,vec3(.02,.42,.55),.12);
  // 泳者
  if(near>.5&&abs(w.y-lz)<.7){
    vec3 ro=vec3(w.x,.62,w.y); float t=0.,d=1.; vec3 p=ro;
    for(int i=0;i<30;i++){ p=ro-vec3(0,t,0); if(p.y<0.) p.xz+=g*.02*(-p.y)*3.; d=body(p,b); if(d<.004||t>1.3)break; t+=d*.9; }
    if(d<.01){ vec3 n=bodyN(p,b); vec3 a=skin(p,b,capc(li));
      vec3 l=normalize(vec3(-.45,.8,-.5)); float df=max(dot(n,l),0.);
      vec3 s=a*(.34+.95*df); s+=pow(max(dot(reflect(-l,n),vec3(0,1,0)),0.),24.)*.35;
      float dep=clamp(-p.y*2.6,0.,.8); s=mix(s,mix(s*vec3(.35,.85,.95),vec3(.03,.5,.62),.35),smoothstep(0.,.25,dep));
      s+=c1*.25*step(p.y,-.02);
      col=s; }
    // 水花与尾流
    float bx=L.x-w.x; vec2 fw=vec2(w.x*5.-L.x*5.+uT*3.,w.y*6.);
    float n1=fbm(fw*1.3);
    float kick=smoothstep(.55,.0,length((w-vec2(L.x-1.45,lz))*vec2(.9,1.9)))*L.z;
    float tail=smoothstep(1.2,1.6,bx)*smoothstep(4.2,1.4,bx)*smoothstep(.42,.05,abs(w.y-lz))*L.z*.5;
    float foam=smoothstep(.42,.75,n1*1.1+kick*.42+tail*.25-.12)*clamp(kick*1.7+tail,0.,1.);
    for(int s=0;s<2;s++){ vec3 hn=uJ[b+5+s*4]; float sp=smoothstep(-.22,-.05,hn.y)*smoothstep(.2,.05,hn.y);
      foam=max(foam,sp*L.z*smoothstep(.24,.02,length(w-hn.xz)+n1*.16)); }
    col=mix(col,vec3(.93,.99,1.),foam*.93);
  }
  // 船形尾波
  if(L.y>.5){ float bx=L.x+.2-w.x; float az=abs(w.y-lz);
    float v=smoothstep(.09,.0,abs(az-bx*.26-.1))*step(0.,bx)*exp(-bx*.7)*L.z; col+=v*vec3(.2,.26,.26); }
  // 绳上的浮子
  if(rope>.5&&abs(zz)<.075){ float k=floor(w.x/.15); float fx=(fract(w.x/.15)-.5)*2.;
    float rr=.066*sqrt(max(1.-pow(abs(fx),5.),0.));
    if(abs(zz)<rr){ float sph=zz/.066; vec3 rc=(k*.15<min(2.6,W*.14)||k*.15>W-min(2.6,W*.14))?vec3(.93,.10,.07):(mod(k,8.)<4.?vec3(.97,.98,.98):vec3(1.,.79,.03));
      col=rc*(1.08-.55*smoothstep(-.6,1.,sph))+.45*smoothstep(.3,.0,abs(sph+.45)); } }
  // 水面高光
  vec3 n=normalize(vec3(-g.x*.16,1.,-g.y*.16)); float spg=pow(max(dot(n,normalize(vec3(.16,1.,.22))),0.),420.);
  col+=spg*vec3(.2,.24,.24); col+=(h0*.012);
  col=mix(col,col+vec3(.05,.09,.09),L.w);
  // 池壁投影
  col*=1.-.35*smoothstep(.35,0.,w.x)-.0; col*=1.-.3*smoothstep(.3,0.,w.y);
  o=vec4(pow(clamp(col,0.,1.),vec3(.92)),1.);
}`;

export const SIDE = COMMON.replaceAll('JN', '18') + `
uniform float uUnit,uLine,uYaw,uCx,uDeep; // 每米像素, 水面线位置(像素,自上), 视角, 画面中心对应的 x, 深度
void main(){
  vec2 f=vec2(gl_FragCoord.x,uRes.y-gl_FragCoord.y);
  float sx=(f.x-uRes.x*.5)/uUnit, sy=(uLine-f.y)/uUnit;
  float wl=.016*sin(sx*3.1+uT*1.5)+.010*sin(sx*7.3-uT*2.1)+.006*sin(sx*15.+uT*3.);
  // 手入水、打腿处扰动水面
  for(int s=0;s<2;s++){ vec3 a=uJ[5+s*4]; wl+=.03*exp(-pow((sx+uCx-a.x)*7.,2.))*smoothstep(-.25,0.,a.y); }
  wl+=.035*exp(-pow((sx+uCx+1.35)*3.4,2.))*(1.+.5*sin(uT*14.+sx*20.));
  float under=smoothstep(.003,-.003,sy-wl); float dep=max(-sy,0.);
  // 水上：场馆的天光与远处池岸
  float up=max(sy,0.);
  vec3 air=mix(vec3(.80,.93,.94),vec3(.965,.985,.98),smoothstep(0.,.75,up));
  float win=smoothstep(.02,.0,abs(fract(sx*.62+.2)-.5)-.36)*smoothstep(.34,.4,up)*smoothstep(1.5,.9,up);
  air=mix(air,vec3(1.),win*.55);
  air=mix(air,vec3(.62,.84,.87),smoothstep(.13,.11,up)*.55);
  float flo=fract(sx*2.6); air=mix(air,mix(vec3(.95,.25,.18),vec3(1.,.83,.2),step(.5,fract(sx*.65))),smoothstep(.022,.012,abs(up-.05))*smoothstep(.5,.4,abs(flo-.5))*.75);
  // 水下
  vec3 wat=mix(vec3(.06,.66,.76),vec3(.012,.36,.49),smoothstep(0.,1.05,dep));
  wat=mix(wat,vec3(.006,.17,.27),smoothstep(.7,2.3,dep+uDeep));
  float ray=0.; { float a=sx+dep*.42; ray=pow(vn(vec2(a*3.1,uT*.18)),2.)*.7+pow(vn(vec2(a*7.7+4.,uT*.3)),3.)*.5; }
  wat+=ray*vec3(.20,.36,.34)*exp(-dep*1.1);
  // 池底
  float fy=1.05-uDeep; if(dep>fy&&uDeep<.5){ float z=1./(dep-fy+.16); vec2 g=vec2(sx*z*.55,z);
    float c=caus(g*.32,uT*.4); vec2 tl=abs(fract(g*vec2(1.6,1.1))-.5);
    vec3 fl=vec3(.03,.42,.54)+c*vec3(.22,.36,.33)*smoothstep(6.,1.,z);
    fl=mix(fl,vec3(.1,.56,.66),smoothstep(.45,.5,max(tl.x,tl.y))*.35*smoothstep(5.,1.,z));
    wat=mix(wat,fl,smoothstep(0.,.35,dep-fy)*.85); }
  // 从水下看到的水面底部
  float ms=exp(-max(wl-sy,0.)*26.); float rip=vn(vec2(sx*9.+uT*.5,uT*.7+dep*30.));
  wat=mix(wat,vec3(.55,.93,.95),ms*(.35+.6*rip)*under);
  vec3 col=mix(air,wat,under);
  // 泳者
  vec3 dir=vec3(-sin(uYaw),0.,-cos(uYaw)),rt=vec3(cos(uYaw),0.,-sin(uYaw));
  if(abs(sx)<2.2&&sy>-1.&&sy<.75){
    float rf=under*.004*sin(sy*26.+uT*2.2+sx*9.);
    vec3 ro=vec3(uCx,0,0)+rt*(sx+rf)+vec3(0,sy,0)-dir*1.7; float t=0.,d=1.; vec3 p=ro;
    for(int i=0;i<56;i++){ p=ro+dir*t; d=body(p,0); if(d<.0018||t>3.4)break; t+=d*.88; }
    if(d<.006){ vec3 n=bodyN(p,0); vec3 a=skin(p,0,vec3(.93,.12,.07));
      vec3 l=normalize(vec3(.35,.95,.55)-.0*dir); float df=max(dot(n,l),0.); float am=.5+.5*n.y;
      float ao=clamp(body(p+n*.09,0)/.09,.25,1.);
      vec3 s=a*(mix(vec3(.30,.33,.38),vec3(.62,.60,.58),am)*ao+df*.78);
      float rim=pow(1.-max(dot(n,-dir),0.),3.);
      if(under>.5){ float c=caus(p.xz*.55+vec2(p.y*.3,0),uT*.5)*smoothstep(-.2,.7,n.y);
        s=s*vec3(.80,.90,.94)+vec3(.0,.035,.05)+c*vec3(.6,.7,.6)+rim*vec3(.10,.42,.46);
        s=mix(s,vec3(.03,.45,.57),clamp((-p.z)*.6+.06,0.,.5)); }
      else { s+=rim*.25+pow(max(dot(reflect(dir,n),l),0.),40.)*.7; }
      col=s; } }
  // 气泡与水花
  for(int s=0;s<2;s++){ vec3 hn=uJ[5+s*4]; vec2 hp=vec2(dot(hn-vec3(uCx,0,0),rt),hn.y); float act=smoothstep(.02,-.08,hn.y);
    for(int i=0;i<12;i++){ float fi=float(i)+float(s)*31.; float a=fract(uT*.7+h21(vec2(fi,2.)));
      vec2 bp=hp+vec2(-a*.5+(h21(vec2(fi,5.))-.5)*.1,a*.10+(h21(vec2(fi,9.))-.5)*.1);
      float r=.004+.010*h21(vec2(fi,3.)); float dd=length(vec2(sx,sy)-bp);
      float ring=smoothstep(r,r*.75,dd)*(.25+.75*smoothstep(r*.5,r,dd)); col=mix(col,vec3(.86,.99,1.),ring*(1.-a)*act*under*.8); } }
  float kx=(sx+uCx+1.42); float n1=fbm(vec2(sx*13.+uT*6.,sy*15.-uT*2.));
  float kf=exp(-kx*kx*7.)*smoothstep(-.34,-.02,sy)*smoothstep(.20,.02,sy); col=mix(col,vec3(.95,1.,1.),smoothstep(.38,.72,n1*.8+kf*.45-.08)*kf*.95);
  // 水面线
  col=mix(col,vec3(.93,1.,1.),smoothstep(.009,.001,abs(sy-wl))*.9);
  o=vec4(pow(clamp(col,0.,1.),vec3(.94)),1.);
}`;
