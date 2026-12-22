/** 两个场景共用的着色器片段。只画水，不画人。 */
export const VERT = `#version 300 es
in vec2 p; void main(){ gl_Position=vec4(p,0.,1.); }`;

export const COMMON = `#version 300 es
precision highp float;
uniform vec2 uRes; uniform float uT;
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
`;

export const MAX_CAPS = 24;
export const TOP = COMMON + `
uniform int uN,uC; uniform vec4 uS[24]; // 泳帽：x, z（泳道单位）, 尾流强度, 半径
uniform float uUnit; // 每条泳道的像素高
const float LW=1.42;
float wave(vec2 p){ return sin(p.x*2.1+uT*1.1+sin(p.y*1.7+uT*.6))*.5+sin(p.y*3.3-uT*1.3+p.x*.8)*.3+(fbm(p*1.5+uT*.25)-.5)*1.3; }
void main(){
  vec2 f=vec2(gl_FragCoord.x,uRes.y-gl_FragCoord.y);
  vec2 w=f/uUnit*LW; float W=uRes.x/uUnit*LW; vec2 e=vec2(.05,0.);
  // 泳帽推开的水：细波纹叠加到水面起伏
  float h0=wave(w); vec2 g=vec2(wave(w+e.xy)-h0,wave(w+e.yx)-h0)/.05;
  float foam=0.,lift=0.,shade=0.;
  float n1=fbm(vec2(w.x*5.+uT*3.4,w.y*7.)),n2=fbm(vec2(w.x*11.+uT*5.,w.y*14.+3.));
  for(int i=0;i<uC;i++){ vec4 s=uS[i]; vec2 d=w-s.xy; float r=length(d);
    shade=max(shade,smoothstep(s.w*1.7,s.w*.5,length(d-vec2(.13,.17))));
    if(abs(d.y)>LW*.62||d.x>.6||d.x<-4.6) continue;
    float ring=sin(r*17.-uT*3.2)*exp(-r*3.4)*smoothstep(s.w*.8,s.w*1.3,r); g+=d/max(r,.05)*ring*.55; 
    float bx=-d.x, az=abs(d.y);
    float arm=smoothstep(.10,.0,abs(az-bx*.17-s.w*.75))*step(0.,bx)*exp(-bx*.62);
    float core=smoothstep(.05+bx*.10+s.w,.0,az)*step(0.,bx)*smoothstep(3.6,.2,bx);
    foam=max(foam,s.z*(smoothstep(.40,.72,n1*.75+n2*.35+core*.34-.13)*core+arm*(.35+n2*.7)));
    lift+=s.z*arm*.25; }
  int li=int(clamp(floor(w.y/LW),0.,float(uN-1))); float lz=(float(li)+.5)*LW;
  vec2 q=w+g*.02;
  vec2 tl=abs(fract(q/.17)-.5); float grout=smoothstep(.43,.49,max(tl.x,tl.y));
  vec3 fl=mix(vec3(.035,.60,.72),vec3(.02,.47,.61),fbm(q*.5+3.));
  fl*=1.+.07*(h21(floor(q/.17))-.5); fl=mix(fl,vec3(.16,.72,.80),grout*.22);
  float cz=abs(q.y-lz); float ln=step(cz,.11)*step(.75,q.x)*step(q.x,W-.75);
  ln=max(ln,step(cz,.34)*(step(abs(q.x-.8),.1)+step(abs(q.x-W+.8),.1)));
  fl=mix(fl,vec3(.012,.16,.25),ln*.62);
  fl*=1.-.5*shade;
  float c1=caus(q*.36+vec2(uT*.01,0),uT*.42),c2=caus(q*.36+.012+vec2(uT*.01,0),uT*.42);
  fl+=vec3(c1,.5*(c1+c2),c2)*vec3(.33,.44,.40);
  float rz=round(w.y/LW)*LW; float rope=step(.5,round(w.y/LW))*step(round(w.y/LW),float(uN)-.5);
  float zz=w.y-rz-sin(w.x*1.3+uT*.8+rz)*.018; float sh=q.y-rz-.16; fl*=1.-.4*rope*smoothstep(.09,.02,abs(sh));
  vec3 col=mix(fl,vec3(.02,.42,.55),.12);
  col+=lift*vec3(.3,.4,.4); col=mix(col,vec3(.93,.99,1.),clamp(foam,0.,1.)*.9);
  if(rope>.5&&abs(zz)<.075){ float k=floor(w.x/.15); float fx=(fract(w.x/.15)-.5)*2.;
    float rr=.062*sqrt(max(1.-pow(abs(fx),5.),0.));
    if(abs(zz)<rr){ float sph=zz/.062; float en=min(2.6,W*.14); vec3 rc=(k*.15<en||k*.15>W-en)?vec3(.93,.10,.07):(mod(k,8.)<4.?vec3(.97,.98,.98):vec3(1.,.79,.03));
      col=rc*(1.08-.55*smoothstep(-.6,1.,sph))+.45*smoothstep(.3,.0,abs(sph+.45)); } }
  vec3 n=normalize(vec3(-g.x*.16,1.,-g.y*.16)); col+=pow(max(dot(n,normalize(vec3(.16,1.,.22))),0.),420.)*vec3(.2,.24,.24);
  col+=h0*.012; col*=1.-.35*smoothstep(.35,0.,w.x); col*=1.-.3*smoothstep(.3,0.,w.y);
  o=vec4(pow(clamp(col,0.,1.),vec3(.92)),1.);
}`;

export const SIDE = COMMON + `
uniform vec3 uJ[18];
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
  vec3 rt=vec3(cos(uYaw),0.,-sin(uYaw));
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
