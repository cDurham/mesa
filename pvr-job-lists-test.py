#!/usr/bin/env python3
"""Does the GPU still draw right, and use less RAM, when each job names its buffers?

    sudo python3 pvr-job-lists-test.py DRIVER_DIR [MINUTES]

For iPads and iPhones with an A7, A8, A8X, A9 or A9X, on a kernel and a Mesa with
the job buffer lists. DRIVER_DIR holds the libvulkan_powervr_mesa.so to test; the
desktop keeps the one it runs on. Nothing is installed or changed: one driver
setting (evict_idle_ms) is lowered for the test and put back at the end.

Each case puts a texture, a buffer or a render target in GPU memory, has the
kernel take all idle GPU memory out of RAM, uses it, and compares every byte with
the same drawing done without that. It then measures how much GPU memory a program
that draws with one of its 64 textures keeps in RAM, with the lists on and off.
MINUTES (default 5) is how long the cases repeat.
"""
import ctypes as C, glob, json, os, random, re, subprocess, sys, tempfile, time

IDLE = '/sys/module/powervr/parameters/evict_idle_ms'
DBG = next(iter(glob.glob('/sys/kernel/debug/dri/*.gpu/gem_evict') + glob.glob('/sys/kernel/debug/dri/*/gem_evict')), None)


def child(mode, end):
    E=C.CDLL('libEGL.so.1'); G=C.CDLL('libGLESv2.so.2')
    E.eglGetPlatformDisplay.restype=C.c_void_p; E.eglCreateContext.restype=C.c_void_p
    G.glGetString.restype=C.c_char_p; G.glMapBufferRange.restype=C.c_void_p
    G.glMapBufferRange.argtypes=[C.c_uint,C.c_ssize_t,C.c_ssize_t,C.c_uint]
    G.glBufferData.argtypes=[C.c_uint,C.c_ssize_t,C.c_char_p,C.c_uint]
    G.glCopyBufferSubData.argtypes=[C.c_uint,C.c_uint,C.c_ssize_t,C.c_ssize_t,C.c_ssize_t]
    G.glBindBufferRange.argtypes=[C.c_uint,C.c_uint,C.c_uint,C.c_ssize_t,C.c_ssize_t]
    G.glVertexAttribPointer.argtypes=[C.c_uint,C.c_int,C.c_uint,C.c_ubyte,C.c_int,C.c_void_p]
    G.glDrawElements.argtypes=[C.c_uint,C.c_int,C.c_uint,C.c_void_p]
    G.glTexSubImage2D.argtypes=[C.c_uint]+[C.c_int]*5+[C.c_uint,C.c_uint,C.c_void_p]
    G.glReadPixels.argtypes=[C.c_int]*4+[C.c_uint,C.c_uint,C.c_void_p]
    G.glClearColor.argtypes=[C.c_float]*4; G.glClearDepthf.argtypes=[C.c_float]
    dpy=C.c_void_p(E.eglGetPlatformDisplay(0x31DD,None,None))
    assert E.eglInitialize(dpy,None,None) and E.eglBindAPI(0x30A0)
    cfg=C.c_void_p(); n=C.c_int()
    E.eglChooseConfig(dpy,(C.c_int*5)(0x3033,0,0x3040,0x40,0x3038),C.byref(cfg),1,C.byref(n))
    if not n.value: cfg=C.c_void_p(None)
    ctx=C.c_void_p(E.eglCreateContext(dpy,cfg,None,(C.c_int*5)(0x3098,3,0x30FB,0,0x3038)))
    assert ctx.value and E.eglMakeCurrent(dpy,None,None,ctx)
    S=512; N=S*S*4; P=64
    rnd=random.Random(7); PAT=[rnd.randbytes(N) for _ in range(3)]
    def sh(t,src):
        s=G.glCreateShader(t); b=C.c_char_p(src.encode()); G.glShaderSource(s,1,C.byref(b),None); G.glCompileShader(s)
        ok=C.c_int(); G.glGetShaderiv(s,0x8B81,C.byref(ok))
        if not ok.value:
            l=C.create_string_buffer(2000); G.glGetShaderInfoLog(s,2000,None,l); sys.exit(l.value.decode())
        return s
    def prog(v,f,xfb=None):
        p=G.glCreateProgram(); G.glAttachShader(p,sh(0x8B31,H+v)); G.glAttachShader(p,sh(0x8B30,H+f))
        if xfb: G.glTransformFeedbackVaryings(p,1,C.byref(C.c_char_p(xfb)),0x8C8C)
        G.glLinkProgram(p); ok=C.c_int(); G.glGetProgramiv(p,0x8B82,C.byref(ok)); assert ok.value; return p
    H='#version 300 es\nprecision highp float; precision highp int; precision highp sampler2D; precision highp sampler2DArray;\n'
    FULL='void main(){vec2 p=vec2((gl_VertexID&1)*4-1,(gl_VertexID&2)*2-1); gl_Position=vec4(p,0.0,1.0);}'
    GRID='gl_PointSize=1.0; gl_Position=vec4((float(i%64)+0.5)/32.0-1.0,(float(i/64)+0.5)/32.0-1.0,0.0,1.0);'
    OUT='flat in vec4 c; out vec4 o; void main(){o=c;}'
    p_solid=prog(FULL,'uniform vec4 k; out vec4 o; void main(){o=k;}')
    p_tex=prog(FULL,'uniform sampler2D t; out vec4 o; void main(){o=texelFetch(t,ivec2(gl_FragCoord.xy),0);}')
    p_two=prog(FULL,'uniform sampler2D t; uniform sampler2D u; out vec4 o; void main(){ivec2 p=ivec2(gl_FragCoord.xy); o=(p.x&1)==0?texelFetch(t,p,0):texelFetch(u,p,0);}')
    p_arr=prog(FULL,'uniform sampler2DArray t; out vec4 o; void main(){o=texelFetch(t,ivec3(gl_FragCoord.xy,3),0);}')
    p_vtex=prog('uniform sampler2D t; flat out vec4 c; void main(){int i=gl_VertexID; c=texelFetch(t,ivec2(i%64,i/64)*8,0);'+GRID+'}',OUT)
    p_attr=prog('layout(location=0) in vec4 a; flat out vec4 c; void main(){int i=gl_VertexID; c=a;'+GRID+'}',OUT)
    p_id=prog('flat out vec4 c; void main(){int i=gl_InstanceID*0+gl_VertexID; c=vec4(float(i&255)/255.0,float(i>>8)/255.0,1.0,1.0);'+GRID+'}',OUT)
    p_ubo=prog('layout(std140) uniform B{uvec4 v[1024];}; flat out vec4 c; void main(){int i=gl_VertexID; uint x=v[i/4][i%4]; c=vec4(x&255u,(x>>8)&255u,(x>>16)&255u,x>>24)/255.0;'+GRID+'}',OUT)
    p_xfb=prog('flat out uvec4 x; void main(){uint i=uint(gl_VertexID); x=uvec4(i,i*2654435761u,i^0x5a5a5a5au,~i); gl_PointSize=1.0; gl_Position=vec4(0,0,0,1);}','flat in uvec4 x; out vec4 o; void main(){o=vec4(1);}',b'x')
    kl=G.glGetUniformLocation(p_solid,b'k')
    G.glUseProgram(p_two); G.glUniform1i(G.glGetUniformLocation(p_two,b'u'),1)
    made=[]
    def gen(f):
        i=C.c_uint(); f(1,C.byref(i)); made.append((f,i.value)); return i.value
    def tex(data=None,levels=1):
        t=gen(G.glGenTextures); G.glBindTexture(0x0DE1,t); G.glTexStorage2D(0x0DE1,levels,0x8058,S,S)
        G.glTexParameteri(0x0DE1,0x2801,0x2600); G.glTexParameteri(0x0DE1,0x2800,0x2600)
        if data: G.glTexSubImage2D(0x0DE1,0,0,0,S,S,0x1908,0x1401,data)
        return t
    def fbo(t,depth=0,level=0):
        f=gen(G.glGenFramebuffers); G.glBindFramebuffer(0x8D40,f); G.glFramebufferTexture2D(0x8D40,0x8CE0,0x0DE1,t,level)
        if depth: G.glFramebufferRenderbuffer(0x8D40,0x8D00,0x8D41,depth)
        assert G.glCheckFramebufferStatus(0x8D40)==0x8CD5; return f
    def rbuf(fmt,samples=0):
        r=gen(G.glGenRenderbuffers); G.glBindRenderbuffer(0x8D41,r); G.glRenderbufferStorageMultisample(0x8D41,samples,fmt,S,S); return r
    def buf(target,data): b=gen(G.glGenBuffers); G.glBindBuffer(target,b); G.glBufferData(target,N,data,0x88E4); return b
    def pixels(f,w=S):
        G.glBindFramebuffer(0x8D40,f); b=C.create_string_buffer(w*w*4); G.glReadPixels(0,0,w,w,0x1908,0x1401,b); return b.raw
    def mapped(target,b):
        G.glBindBuffer(target,b); p=G.glMapBufferRange(target,0,N,1); d=C.string_at(p,N); G.glUnmapBuffer(target); G.glBindBuffer(target,0); return d
    def full(p): G.glUseProgram(p); G.glDrawArrays(4,0,3)
    def solid(*k): G.glUseProgram(p_solid); G.glUniform4fv(kl,1,(C.c_float*4)(*k)); G.glDrawArrays(4,0,3)
    def new(w=S,clear=True):
        f=fbo(tex()); G.glViewport(0,0,w,w)
        if clear: G.glClearColor(0,0,0,0); G.glClear(0x4000)
        return f
    def scissor(x,y,w,h,do): G.glEnable(0x0C11); G.glScissor(x,y,w,h); do(); G.glDisable(0x0C11)
    def merge(a,b,box):
        x,y,w,h=box; m=bytearray(a)
        for r in range(y,y+h): m[(r*S+x)*4:(r*S+x+w)*4]=b[(r*S+x)*4:(r*S+x+w)*4]
        return bytes(m)
    other=None; stat={}
    def counts(): return {k:int(v) for k,v in re.findall(r'\b(evict|restore)=(\d+)',open(DBG).read())}
    def idle(on):
        G.glFlush()
        if not on: return
        G.glFinish(); f=C.c_int(); G.glGetIntegerv(0x8CA6,C.byref(f)); vp=(C.c_int*4)(); G.glGetIntegerv(0x0BA2,vp)
        G.glBindFramebuffer(0x8D40,other); G.glViewport(0,0,S,S)
        for i in range(3): solid(0,0,1,1); G.glFinish()
        G.glBindFramebuffer(0x8D40,f.value); G.glViewport(*vp); time.sleep(0.15)
        a=counts(); open(DBG,'w').write('900'); b=counts(); stat['evict']=b['evict']-a['evict']; stat['r0']=b['restore']
    def bind(t,unit=0,target=0x0DE1): G.glActiveTexture(0x84C0+unit); G.glBindTexture(target,t); G.glActiveTexture(0x84C0)
    def c_tex_fs(e): t=tex(PAT[0]); f=new(); idle(e); bind(t); full(p_tex); return pixels(f),PAT[0]
    def c_two_tex(e):
        t=tex(PAT[0]); u=tex(PAT[1]); f=new(); idle(e); bind(t); bind(u,1); full(p_two)
        return pixels(f),b''.join((PAT[0] if i%2==0 else PAT[1])[i*4:i*4+4] for i in range(S*S))
    def c_tex_array(e):
        t=gen(G.glGenTextures); G.glBindTexture(0x8C1A,t); G.glTexStorage3D(0x8C1A,1,0x8058,S,S,4); G.glTexParameteri(0x8C1A,0x2801,0x2600); G.glTexParameteri(0x8C1A,0x2800,0x2600)
        G.glTexSubImage3D(0x8C1A,0,0,0,3,S,S,1,0x1908,0x1401,PAT[2]); f=new(); idle(e); bind(t,0,0x8C1A); full(p_arr); return pixels(f),PAT[2]
    def c_tex_vs(e):
        t=tex(PAT[0]); f=new(P); idle(e); bind(t); G.glUseProgram(p_vtex); G.glDrawArrays(0,0,4096)
        return pixels(f,P),b''.join(PAT[0][((i//64*8)*S+i%64*8)*4:][:4] for i in range(4096))
    def c_ubo(e):
        b=buf(0x8A11,PAT[1]); f=new(P); idle(e); G.glBindBufferRange(0x8A11,0,b,N//2,16384); G.glUseProgram(p_ubo); G.glDrawArrays(0,0,4096); return pixels(f,P),PAT[1][N//2:N//2+16384]
    def c_vertex(e):
        b=buf(0x8892,PAT[1]); f=new(P); idle(e); G.glBindBuffer(0x8892,b); G.glEnableVertexAttribArray(0); G.glVertexAttribPointer(0,4,0x1401,1,256,None)
        G.glUseProgram(p_attr); G.glDrawArrays(0,0,4096); G.glDisableVertexAttribArray(0); return pixels(f,P),b''.join(PAT[1][i*256:i*256+4] for i in range(4096))
    def c_index(e):
        ids=list(range(4096)); random.Random(3).shuffle(ids); ids=ids[:2048]; one=b''.join(i.to_bytes(4,'little') for i in ids)
        b=buf(0x8893,one*(N//len(one))); f=new(P); idle(e); G.glBindBuffer(0x8893,b); G.glUseProgram(p_id); G.glDrawElements(0,2048,0x1405,N-len(one)); G.glBindBuffer(0x8893,0)
        s=set(ids); return pixels(f,P),b''.join(bytes((i&255,i>>8,255,255)) if i in s else bytes(4) for i in range(4096))
    def c_blit(e):
        s=fbo(tex(PAT[0])); d=new(); idle(e); G.glBindFramebuffer(0x8CA8,s); G.glBindFramebuffer(0x8CA9,d); G.glBlitFramebuffer(0,0,S,S,0,0,S,S,0x4000,0x2600); return pixels(d),PAT[0]
    def c_blit_scaled(e):
        s=fbo(tex(PAT[0])); d=new(); idle(e); G.glBindFramebuffer(0x8CA8,s); G.glBindFramebuffer(0x8CA9,d); G.glBlitFramebuffer(0,0,S,S,0,0,S//2,S//2,0x4000,0x2601); return pixels(d),None
    def c_copy_tex(e):
        d=tex(PAT[1]); s=fbo(tex(PAT[0])); idle(e); G.glBindFramebuffer(0x8D40,s); bind(d); G.glCopyTexSubImage2D(0x0DE1,0,16,16,16,16,100,100); return pixels(fbo(d)),merge(PAT[1],PAT[0],(16,16,100,100))
    def c_copy_buffer(e):
        s=buf(0x8F36,PAT[0]); d=buf(0x8F37,PAT[1]); idle(e); G.glBindBuffer(0x8F36,s); G.glBindBuffer(0x8F37,d); G.glCopyBufferSubData(0x8F36,0x8F37,4096,8192,N//2); G.glBindBuffer(0x8F37,0); G.glBindBuffer(0x8F36,0)
        return mapped(0x8F36,d),PAT[1][:8192]+PAT[0][4096:4096+N//2]+PAT[1][8192+N//2:]
    def c_mipmap(e): t=tex(PAT[0],3); idle(e); bind(t); G.glGenerateMipmap(0x0DE1); return pixels(fbo(t,0,1),S//2)+pixels(fbo(t,0,2),S//4),None
    def c_xfb(e):
        b=buf(0x8C8E,PAT[0]); f=new(); idle(e); G.glBindBufferRange(0x8C8E,0,b,65536,65536); G.glUseProgram(p_xfb); G.glEnable(0x8C89); G.glBeginTransformFeedback(0); G.glDrawArrays(0,0,4096); G.glEndTransformFeedback(); G.glDisable(0x8C89); G.glBindBufferBase(0x8C8E,0,0); G.glFinish()
        M=0xffffffff; w=b''.join(b''.join(x.to_bytes(4,'little') for x in(i,i*2654435761&M,i^0x5a5a5a5a,~i&M)) for i in range(4096)); return mapped(0x8C8E,b),PAT[0][:65536]+w+PAT[0][131072:]
    def c_upload_part(e):
        t=tex(PAT[0]); idle(e); bind(t); G.glPixelStorei(0x0CF2,S); G.glPixelStorei(0x0CF3,60); G.glPixelStorei(0x0CF4,50); G.glTexSubImage2D(0x0DE1,0,50,60,200,100,0x1908,0x1401,PAT[1])
        for k in(0x0CF2,0x0CF3,0x0CF4): G.glPixelStorei(k,0)
        return pixels(fbo(t)),merge(PAT[0],PAT[1],(50,60,200,100))
    def c_target_load(e):
        f=fbo(tex(PAT[0])); G.glViewport(0,0,S,S); idle(e); G.glBindFramebuffer(0x8D40,f); scissor(30,40,100,50,lambda:solid(0,1,0,1)); return pixels(f),merge(PAT[0],b'\x00\xff\x00\xff'*(S*S),(30,40,100,50))
    def c_clear_part(e):
        f=fbo(tex(PAT[0])); idle(e); G.glBindFramebuffer(0x8D40,f); G.glClearColor(1,0,0,1); scissor(30,40,100,50,lambda:G.glClear(0x4000)); return pixels(f),merge(PAT[0],b'\xff\x00\x00\xff'*(S*S),(30,40,100,50))
    def c_depth_load(e):
        f=fbo(tex(),rbuf(0x81A6)); G.glViewport(0,0,S,S); G.glEnable(0x0B71); G.glDepthMask(1); G.glClearColor(0,0,1,1); G.glClearDepthf(1.0); G.glClear(0x4100); G.glClearDepthf(0.25); scissor(0,0,S,S//2,lambda:G.glClear(0x0100))
        idle(e) if e else G.glFinish(); G.glBindFramebuffer(0x8D40,f); solid(0,1,0,1); G.glDisable(0x0B71); return pixels(f),b'\x00\x00\xff\xff'*(S*S//2)+b'\x00\xff\x00\xff'*(S*S//2)
    def c_msaa_resolve(e):
        m=gen(G.glGenFramebuffers); G.glBindFramebuffer(0x8D40,m); G.glFramebufferRenderbuffer(0x8D40,0x8CE0,0x8D41,rbuf(0x8058,4)); G.glViewport(0,0,S,S)
        bind(tex(PAT[2])); full(p_tex); d=new(); idle(e); G.glBindFramebuffer(0x8CA8,m); G.glBindFramebuffer(0x8CA9,d); G.glBlitFramebuffer(0,0,S,S,0,0,S,S,0x4000,0x2600); return pixels(d),PAT[2]
    def c_unpack_pbo(e):
        b=buf(0x88EC,PAT[1]); G.glBindBuffer(0x88EC,0); t=tex(PAT[0]); idle(e); G.glBindBuffer(0x88EC,b); bind(t); G.glTexSubImage2D(0x0DE1,0,0,0,S,S,0x1908,0x1401,None); G.glBindBuffer(0x88EC,0); return pixels(fbo(t)),PAT[1]
    def c_pack_pbo(e):
        f=fbo(tex(PAT[2])); b=buf(0x88EB,PAT[1]); G.glBindBuffer(0x88EB,0); idle(e); G.glBindFramebuffer(0x8D40,f); G.glBindBuffer(0x88EB,b); G.glReadPixels(0,0,S,S,0x1908,0x1401,None); G.glBindBuffer(0x88EB,0); G.glFinish(); return mapped(0x88EB,b),PAT[2]
    def c_query(e):
        q=gen(G.glGenQueries); f=new(P); G.glBeginQuery(0x8C2F,q); full(p_solid); G.glEndQuery(0x8C2F); idle(e); r=C.c_uint(); G.glGetQueryObjectuiv(q,0x8866,C.byref(r)); return bytes([r.value]),b'\x01'

    cases = {k[2:]: v for k, v in locals().items() if k.startswith('c_')}
    vao = gen(G.glGenVertexArrays); G.glBindVertexArray(vao); G.glPixelStorei(0x0CF5, 1); G.glPixelStorei(0x0D05, 1)
    G.glDisable(0x0BD0); other = fbo(tex()); kept = len(made)
    def clean():
        while len(made) > kept:
            f, i = made.pop(); G[f.__name__.replace('Gen', 'Delete')](1, C.byref(C.c_uint(i)))
        G.glFinish()
    say = lambda **k: print('@' + json.dumps(k), flush=True)
    say(driver=G.glGetString(0x1F01).decode() + ', ' + G.glGetString(0x1F02).decode())
    if mode == 'memory':
        ts = [tex(PAT[i % 3]) for i in range(64)]; f = new()
        for t in ts: bind(t); full(p_tex)
        G.glFinish()
        for r in range(3):
            idle(True); G.glBindFramebuffer(0x8D40, f); bind(ts[r]); full(p_tex); G.glFinish()
            say(ram=in_ram())
        return
    seen = 0
    while not seen or time.time() < end:
        for name, case in cases.items():
            ref, exp = case(False); G.glFinish()
            base = (exp is None or ref == exp) and not G.glGetError()
            got, _ = case(True); G.glFinish()
            say(case=name, base=base, wrong=sum(a != b for a, b in zip(got, ref)) if got != ref else 0,
                err=G.glGetError(), out=stat['evict'], back=counts()['restore'] - stat['r0'])
            clean()
        seen += 1


def in_ram():
    """Bytes of this process's GPU buffers that are in RAM."""
    mine, seen = False, {}
    for l in open(os.path.dirname(DBG) + '/gem_objects'):
        m = re.match(r'client \d+ pid (\d+) ', l)
        if m: mine = int(m[1]) == os.getpid(); continue
        if not l.startswith(' '): mine = False; continue
        m = re.search(r'backed=(\d+)', l)
        if mine and m: seen[l.split()[0]] = int(m[1])
    return sum(seen.values())


def run(mode, lists, end=0):
    env = dict(os.environ, VK_DRIVER_FILES=ICD, MESA_LOADER_DRIVER_OVERRIDE='zink', PVR_I_WANT_A_BROKEN_VULKAN_DRIVER='1',
               PVR_JOB_BOS=str(lists), LD_LIBRARY_PATH=DIR)
    p = subprocess.Popen([sys.executable, os.path.abspath(__file__), '--child', mode, str(end)], env=env, text=True,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    out, other = [], []
    for l in p.stdout:
        if l.startswith('@'): out.append(json.loads(l[1:]))
        else: other.append(l.rstrip())
    return p.wait(), out, other


def line(good, what):
    print(('PASS  ' if good else 'FAIL  ') + what, flush=True); return good


def read(p):
    try: return open(p, 'rb').read().replace(b'\0', b' ').decode().strip()
    except OSError: return '?'


if sys.argv[1:2] == ['--child']:
    child(sys.argv[2], float(sys.argv[3])); sys.exit()
if len(sys.argv) < 2 or os.geteuid(): sys.exit(__doc__)
DIR = os.path.abspath(sys.argv[1]); minutes = float(sys.argv[2]) if len(sys.argv) > 2 else 5
so = DIR + '/libvulkan_powervr_mesa.so'
if not os.path.exists(so): sys.exit('no libvulkan_powervr_mesa.so in ' + DIR)
if not DBG: sys.exit('the PowerVR driver is not running (on an A7, A8X or A9X it needs powervr.exp_hw_support=1)')
ICD = tempfile.mkdtemp() + '/icd.json'
json.dump({'file_format_version': '1.0.1', 'ICD': {'library_path': so, 'api_version': '1.2.0'}}, open(ICD, 'w'))
print('device ', read('/proc/device-tree/model'), '|', read('/proc/device-tree/compatible').split()[-1])
print('kernel ', os.uname().release)
try: [C.CDLL(l) for l in glob.glob(DIR + '/*.so.*')]; C.CDLL(so)
except OSError as e: print('RESULT: NOT RUN, the driver does not load:', e, '(is the system up to date?)'); sys.exit(2)
mark = 'job-lists-test %d' % time.time(); open('/dev/kmsg', 'w').write(mark + '\n')
ok = line('bo-named' in open(DBG).read(), 'the kernel has the job buffer lists')
ok &= line(b'PVR_JOB_BOS' in open(so, 'rb').read(), 'the driver has them too')
if not ok: print('RESULT: NOT RUN, wrong kernel or driver'); sys.exit(2)
old = open(IDLE).read(); t0 = time.time()
try:
    open(IDLE, 'w').write('0')
    code, res, other = run('draw', 1, time.time() + minutes * 60)
    mem = {n: run('memory', n) for n in (0, 1)}
finally: open(IDLE, 'w').write(old)
print('driver ', next((r['driver'] for r in res if 'driver' in r), '?'))
res = [r for r in res if 'case' in r]; names = dict.fromkeys(r['case'] for r in res)
skip = [n for n in names if any(r['case'] == n and not r['base'] for r in res)]
bad = sorted({r['case'] for r in res if r['case'] not in skip and (r['wrong'] or r['err'])})
ok &= line(code == 0 and len(names) > 0, 'the test ran to its end (exit %d)' % code)
if code: print('\n'.join('      ' + l for l in other[-6:]))
ok &= line(not bad and len(names) > len(skip), '%d of %d kinds of drawing right after their memory was taken out, %d rounds%s' % (
    len(names) - len(skip) - len(bad), len(names) - len(skip), len(res) // max(len(names), 1), ': WRONG ' + ', '.join(bad) if bad else ''))
if skip: print('      not counted, wrong without the memory being taken out too: ' + ', '.join(skip))
moved = sum(r['back'] for r in res)
ok &= line(moved > 0, '%d buffers taken out, %d brought back' % (sum(r['out'] for r in res), moved))
mb = {n: sorted(r['ram'] for r in mem[n][1] if 'ram' in r) for n in mem}
if all(len(v) == 3 for v in mb.values()):
    off, on = mb[0][1] / 2**20, mb[1][1] / 2**20
    ok &= line(on < off / 2, 'a program with 64 MiB of textures that draws with one keeps %.0f MiB in RAM, %.0f MiB without the lists' % (on, off))
else: ok &= line(False, 'the memory test did not finish')
log = subprocess.run(['dmesg'], capture_output=True, text=True).stdout.split(mark)[-1]
faults = [l for l in log.splitlines() if re.search('powervr|pvr', l) and re.search('fault|hang|refused|lockup|timed out|error', l, re.I)]
ok &= line(not faults, '%d GPU errors in the kernel log' % len(faults))
for l in faults[:6]: print('      ' + l)
print('RESULT: %s (%d s)' % ('PASS' if ok else 'FAIL', time.time() - t0))
sys.exit(not ok)
