import * as T from 'three'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'

const bell = (v: number) => Math.exp(-v * v)

// Painéis luminosos de estúdio em HDR. As faixas estreitas evidenciam os chanfros.
function studio() {
  const w = 512, h = 256
  const data = new Float32Array(w * h * 4)
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const u = x / w, v = y / h
      const panel = (u0: number, v0: number, width: number, height: number) =>
        Math.abs(u-u0)<width && Math.abs(v-v0)<height ? 1 : 0
      const white = .026 + 2.9*panel(.48,.63,.034,.23) + 4*panel(.7,.65,.03,.14)
        + 1.8*panel(.88,.75,.14,.09) + 4.8*panel(.846,.58,.003,.148)
        + 2*panel(.965,.5,.008,.44) + 6*panel(.55,.321,.18,.014)
        + 1.8*panel(.32,.55,.009,.19) + .25*panel(.27,.56,.04,.19)
      const amber = 3.1*panel(.823,.553,.09,.004) + 1.6*panel(.85,.465,.12,.026)
      const i = 4*(y*w+x)
      data[i] = .83*white + amber
      data[i+1] = .92*white + amber*.64
      data[i+2] = white + amber*.39
      data[i+3] = 1
    }
  }
  const env = new T.DataTexture(data,w,h,T.RGBAFormat,T.FloatType)
  env.mapping = T.EquirectangularReflectionMapping
  env.needsUpdate = true
  return env
}

function grain(name: string, w = 256, h = 512) {
  let seed = 172
  function noise() {
    seed = (seed*16807)%2147483647
    return seed/2147483647 - .5
  }
  const data = new Uint8ClampedArray(w*h*4)
  for (let x = 0; x < w; x++) {
    const striation = 18*noise()
    for (let y = 0; y < h; y++) {
      const u = x/w, v = y/h, i = 4*(y*w+x)
      let tone = 209 + striation + 15*noise()
      if (name === 'Concreto') {
        tone = 207 + 74*noise() + 11*Math.cos(x*.6+y*.7)*Math.cos(y*.55)
      } else if (name === 'Cordao') {
        tone = 158 + 91*Math.sin(2*Math.PI*(6*u+163*v))
      } else {
        tone -= 77*bell(u/.065) + 55*bell((1-u)/.05) + 60*bell((1-v)/.025)
      }
      data[i] = data[i+1] = data[i+2] = tone
      data[i+3] = 255
    }
  }
  const map = new T.DataTexture(new Uint8Array(data.buffer),w,h)
  map.minFilter = T.LinearMipmapLinearFilter
  map.magFilter = T.LinearFilter
  map.generateMipmaps = true
  map.needsUpdate = true
  return map
}

export async function loadScene(canvas: HTMLCanvasElement, context: WebGL2RenderingContext) {
  const renderer = new T.WebGLRenderer({canvas, context, antialias:true})
  renderer.toneMapping = T.ACESFilmicToneMapping
  renderer.toneMappingExposure = 1.1
  const scene = new T.Scene()
  scene.background = new T.Color(0x081923)
  scene.environment = studio()
  scene.fog = new T.FogExp2(0x04131d,.017)
  const model = (await new GLTFLoader().loadAsync((location.pathname.startsWith('/elevadores/') ? '/elevadores' : '') + '/static/3d/elevador.glb')).scene
  scene.add(model)
  const camera = new T.PerspectiveCamera(30,1,.1,40)
  const materials = new Map<string,T.MeshStandardMaterial>()
  model.traverse(child => {
    if (child instanceof T.Mesh) materials.set(child.material.name,child.material)
  })
  for (const name of ['Escovado','Inox','Concreto','Cordao']) {
    const material = materials.get(name)!
    material.map = grain(name)
    material.bumpMap = material.map
    material.bumpScale = name === 'Concreto' ? .03 : .0015
  }
  const pivot = new T.Vector3(.76,0,1.02)
  scene.add(new T.HemisphereLight(0xd3deed,0x70706b,.54))
  function lamp(x:number,y:number,z:number,color:number,intensity:number,range:number) {
    const light = new T.PointLight(color,intensity,range)
    light.position.set(x,y,z)
    scene.add(light)
  }
  for(const s of [-1,1]){
    lamp(s*.385,1.124,1.163,0xffbb76,.42,.84)
    lamp(s*2.2,0,-.4,0x00dacb,3.4,4.7)
    lamp(s*2.11,1.32,.05,0x00eed7,1.48,3.25)
  }
  lamp(1,2.76,3.2,0xffedde,12,7)
  lamp(-2,-1,3,0xffebd4,4,7)
  lamp(-1,1.39,4,0xcaddff,6,8)
  lamp(3.33,-1.74,1.28,0xffc98e,2,3)
  lamp(3.72,2,1.48,0xd7ecff,5,6)

  return (width:number,height:number,focus:number,turn:number) => {
    const scale = Math.min(window.devicePixelRatio || 1,2,1700/Math.max(width,height))
    if (canvas.width !== Math.floor(width*scale) || canvas.height !== Math.floor(height*scale)) {
      renderer.setSize(width*scale,height*scale,false)
    }
    const aspect = width/height
    const angle = .487 - .235*focus + turn
    const distance = 10.2 - focus*3.88
    const elevation = -2.49 + focus*1.76
    const center = .95*focus
    camera.position.set(Math.sin(angle)*distance,elevation,center+Math.cos(angle)*distance)
    camera.lookAt(0,elevation,center)
    camera.fov = T.MathUtils.radToDeg(2*Math.atan(.268*Math.max(1,.94/aspect)))
    // Deslocamento óptico para manter as guias verticais no enquadramento.
    const offset = elevation*height/(2*distance*Math.tan(T.MathUtils.degToRad(camera.fov*.5)))
    camera.setViewOffset(width,height,0,offset,width,height)
    camera.updateMatrixWorld()
    materials.get('Escovado')!.emissive.setRGB(.15*focus,.038*focus,.003*focus)
    renderer.render(scene,camera)
    const point = pivot.clone().project(camera)
    return {x:(1+point.x)*width/2,y:(1-point.y)*height/2}
  }
}
