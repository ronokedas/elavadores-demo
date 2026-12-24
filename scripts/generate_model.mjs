// Recriar a partir da raiz com node scripts/generate_model.mjs (Node 22+).
import { writeFile } from 'node:fs/promises'
import * as T from '../frontend/node_modules/three/build/three.module.js'
import { GLTFExporter } from '../frontend/node_modules/three/examples/jsm/exporters/GLTFExporter.js'
import { RoundedBoxGeometry } from '../frontend/node_modules/three/examples/jsm/geometries/RoundedBoxGeometry.js'

// O exportador usa a interface FileReader de navegadores para o buffer binário.
globalThis.FileReader = class {
  async readAsArrayBuffer(blob) {
    this.result = await blob.arrayBuffer()
    this.onloadend()
  }
}
const model = new T.Scene()
const group = name => {
  const assembly = new T.Group()
  assembly.name = name
  model.add(assembly)
  return assembly
}
const shaft = group('Poco')
const guides = group('Guias')
const car = group('Cabine')
const operator = group('Operador')
const ropes = group('Cabos')
const counter = group('Contrapeso')

function finish(name, color, metalness, roughness, emissive = 0) {
  return new T.MeshStandardMaterial({name, color, metalness, roughness, emissive})
}
const black = finish('Borracha',0x111417,.1,.8)
const blue = finish('Estrutura',0x25363e,.65,.36)
const dark = finish('Ferro',0x434851,.75,.32)
const steel = finish('Aco',0x8e989f,.86,.24)
const silver = finish('Inox',0xd4d4d4,.93,.21)
const chrome = finish('Cromo',0xf5faff,.94,.13)
const door = finish('Escovado',0xddd9d7,.83,.3)
const gold = finish('Amarelo',0xf6a20b,.48,.27)
const concrete = finish('Concreto',0x797a78,.04,.93)
const wall = finish('Parede',0x0c2028,.3,.74)
const light = finish('Luminaria',0xfff7dd,.1,.28,0xffe7cc)
light.emissiveIntensity = 5
const accent = finish('Led',0x00b4a7,.4,.28,0x05a091)
const cable = finish('Cordao',0xc3bfb6,.78,.42)

// Reutilizar malhas mantém o GLB compacto, inclusive nas peças chanfradas.
const geometries = new Map()
function part(parent, mat, key, makeGeometry, x,y,z) {
  if (!geometries.has(key)) geometries.set(key,makeGeometry())
  const item = new T.Mesh(geometries.get(key),mat)
  item.position.set(x,y,z)
  parent.add(item)
  return item
}
function box(g,mat,x,y,z,w,h,d,bevel=.006) {
  if (!bevel) {
    part(g,mat,'box',()=>new T.BoxGeometry(),x,y,z).scale.set(w,h,d)
    return
  }
  const key = [w,h,d,bevel].join('/')
  part(g,mat,key,()=>new RoundedBoxGeometry(w,h,d,1,bevel),x,y,z)
}
function drum(g,mat,x,y,z,r,t,n=28) {
  const m = part(g,mat,'drum'+n,()=>new T.CylinderGeometry(1,1,1,n),x,y,z)
  m.rotation.x = Math.PI/2
  m.scale.set(r,t,r)
}
function bolt(g,x,y,z) {
  drum(g,dark,x,y,z,.029,.009,12)
  drum(g,silver,x,y,z+.011,.021,.018,6)
}

// Poço com lajes em corte, montantes e chumbadores.
box(shaft,wall,0,0,-2.14,18,18,.25,0)
for (let i=-5;i<=4;i++) {
  box(shaft,blue,i*1.22,0,-1.98,.14,16,.16)
  box(shaft,black,i*1.22+.09,0,-1.99,.03,16,.11,0)
}
for (const s of [-1,1]) {
  const x = s*2.65
  box(shaft,concrete,x,0,.08,.34,16,.54)
  box(shaft,wall,x+s*1.33,0,-.15,2.35,16,.92,0)
  box(shaft,blue,x-s*.51,0,-.14,.24,16,.28)
  box(shaft,accent,x-s*.47,0,.01,.033,16,.035)
  for (const y of [-4.6,-1.55,1.5,4.55]) {
    box(shaft,concrete,x+s*.84,y,.18,2.36,.28,1.76,.012)
    box(shaft,wall,x+s*.84,y-.16,.02,2.24,.04,1.4,0)
  }
  for (const z of [-.94,1.16]) {
    const rail = 1.29*s
    box(guides,blue,rail,0,z,.205,14,.17)
    box(guides,black,rail,0,z+.064,.14,14,.083)
    for (const k of [-1,1]) {
      box(guides,steel,rail+k*.08,0,z+.084,.033,14,.055)
      box(guides,silver,rail+k*.031,0,z+.09,.009,14,.056,.002)
    }
    box(guides,steel,rail,0,z+.115,.042,14,.092)
    box(guides,chrome,rail,0,z+.164,.017,14,.011,.002)
    for (let i=-2;i<=2;i++) {
      const y = i*1.58
      box(guides,dark,rail,y,z-.075,.405,.174,.114)
      for (const k of [-1,1]) {
        box(guides,steel,rail+k*.145,y,z,.095,.15,.078)
        bolt(guides,rail+k*.145,y,z+.046)
      }
      box(guides,blue,rail+s*.12,y,.05,.076,.147,1.98)
    }
  }
}

// Carro, nervuras e soleiras.
box(car,blue,0,0,0,2.04,2.66,1.84,.025)
for (const s of [-1,1]) {
  box(car,dark,s*1.034,0,0,.034,2.51,1.71)
  for (const z of [-.87,-.42,.42,.87]) {
    box(car,blue,s*1.07,0,z,.071,2.71,.066)
    box(car,steel,s*1.109,0,z,.009,2.61,.014,0)
  }
  box(car,accent,s*1.043,1.18,0,.05,.037,1.78)
  box(car,black,s*.925,0,1,.232,2.54,.23)
  box(car,silver,s*.912,0,1.029,.206,2.462,.205)
  box(car,chrome,s*1.012,0,1.14,.014,2.455,.018,.003)
  box(car,steel,s*.813,0,1.055,.019,2.431,.171,.003)
  const leaf = group(s<0?'PortaEsquerda':'PortaDireita')
  box(leaf,door,s*.408,0,.969,.801,2.45,.095,.005)
  box(leaf,chrome,s*.011,0,1.017,.006,2.45,.009,.002)
  box(car,dark,0,s*1.34,.08,2.146,.135,2.17)
  box(car,silver,0,s*1.293,1.065,2.122,.149,.215)
  box(car,chrome,0,s*1.223,1.172,2.122,.009,.014,.003)
  box(car,black,0,s*1.355,1.155,2.094,.013,.038,0)
  for (const z of [-.84,0,.84]) {
    box(car,dark,0,s*1.436,z,2.168,.095,.105)
    box(car,steel,0,s*1.477,z,2.205,.02,.14)
  }
  box(car,blue,s*.81,-1.444,0,.092,.103,1.88)
  box(car,dark,s*.32,-1.444,0,.081,.103,1.88)
  box(car,dark,s*.385,1.206,1.094,.366,.026,.114)
  box(car,light,s*.385,1.19,1.094,.29,.009,.086,.003)
  for (const v of [-1,1]) {
    box(car,steel,s*1.061,v*1.434,.982,.093,.162,.108)
    bolt(car,s*1.061,v*1.434,1.041)
  }
}

// Operador de portas com polias, correia, motor e fixadores.
box(operator,black,0,1.685,.876,2.16,.464,.344)
box(operator,dark,0,1.692,1.062,2.096,.441,.082)
for (const s of [-1,1]) {
  box(operator,steel,0,1.69+s*.19,1.141,2.118,.089,.123)
  box(operator,silver,0,1.69+s*.225,1.194,2.12,.019,.057)
  for (const x of [-.986,-.571,.19,.951]) bolt(operator,x,1.69+s*.187,1.209)
  box(operator,black,.312,1.69+s*.123,1.23,.692,.033,.069)
}
box(operator,steel,-.487,1.691,1.18,.741,.316,.224,.022)
box(operator,silver,-.487,1.839,1.24,.724,.022,.098)
box(operator,dark,-.113,1.69,1.195,.119,.357,.223)
for (const [x,r] of [[-.032,.092],[.635,.146]]) {
  drum(operator,black,x,1.688,1.228,r+.034,.123)
  drum(operator,steel,x,1.688,1.291,r+.008,.042)
  drum(operator,x>0?gold:dark,x,1.688,1.32,r,.043)
  drum(operator,black,x,1.688,1.346,r*.57,.014)
  drum(operator,x>0?gold:silver,x,1.688,1.357,r*.47,.019)
  bolt(operator,x,1.688,1.377)
}
for (const x of [-.796,-.17]) for (const y of [1.58,1.81]) bolt(operator,x,y,1.302)

// Contrapeso empilhado e cabos de suspensão.
const cx=1.716
for(let i=0;i<10;i++) {
  const y=-1.585+i*.144
  box(counter,dark,cx,y,.021,.24,.14,.837,.011)
  box(counter,steel,cx,y+.059,.445,.226,.006,.005,0)
}
for (const s of [-1,1]) {
  box(counter,blue,cx, -.931,.023+s*.421,.079,1.556,.059)
  box(counter,steel,cx, -.931,.023+s*.451,.038,1.438,.011,.003)
  for (const y of [-1.65,-.199]) box(counter,gold,cx,y,.021+s*.407,.145,.134,.122)
}
for (let i=-2;i<=2;i++) {
  const z=.022+i*.17
  drum(counter,gold,cx,-.159,z,.046,.15,8)
  box(counter,gold,cx,-.12,z,.079,.198,.071)
  for(const [x,base,dz] of [[cx,-.045,z],[i*.107,1.445,-.154]]) {
    const cord = part(ropes,cable,'cord',()=>new T.CylinderGeometry(1,1,1,12),x,base+3.61,dz)
    cord.scale.set(.019,7.22,.019)
  }
}
const data = await new GLTFExporter().parseAsync(model,{binary:true})
await writeFile(new URL('../static/3d/elevador.glb',import.meta.url),new Uint8Array(data))
