// Original diagrams, shared by the native Android and web renderers.
// The two outputs use the same viewport, path data, colours and group transforms.
import { writeFileSync, mkdirSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
process.chdir(fileURLToPath(new URL("..", import.meta.url)));
const android = "mobile/app/src/main/res/drawable";
const web = "frontend/src/exam-art";
mkdirSync(web, { recursive: true });
const ink="#154750", teal="#087B77", mint="#A6E1D3", white="#FFFEF8", glass="#173744",
  light="#E6F5F1", skin="#E5A36C", skin2="#C7794C", hair="#372F36", orange="#C04B20", gold="#FFC966", green="#95F0CA";
const path=(d,fill=white,stroke=ink,w=2.6)=>({d,fill,stroke,w});
const line=(d,stroke=ink,w=2.8)=>path(d,null,stroke,w);
const solid=(d,f)=>path(d,f,null,0);
const rect=(x,y,w,h,r,fill=white,stroke=ink,sw=2.6)=>path(
  `M${x+r} ${y}h${w-2*r}q${r} 0 ${r} ${r}v${h-2*r}q0 ${r} -${r} ${r}h-${w-2*r}q-${r} 0 -${r} -${r}v-${h-2*r}q0 -${r} ${r} -${r}Z`,fill,stroke,sw);
const dot=(x,y,r,f=white,s=null,w=2.6)=>path(`M${x-r} ${y}a${r} ${r} 0 1 0 ${2*r} 0a${r} ${r} 0 1 0 -${2*r} 0Z`,f,s,w);
const group=(x,y,angle,items,scale=1)=>({x,y,angle,items,scale});
const arrow=(x,y,angle,n=29)=>group(x,y,angle,[line(`M-${n} 0H0m-10 -9 10 9-10 9`,orange,5)]);
const ping=(x,y)=>group(x,y,0,[line("M0 -10Q9 0 0 10M7 -17Q21 0 7 17M15 -23Q33 0 15 23",teal,3.5)]);
const check=(x,y)=>[dot(x,y,14,teal),line(`M${x-7} ${y}l5 5 9 -11`,white,3.4)];
const base=()=>[solid("M32 123Q150 111 268 123Q150 139 32 123", "#BADFD7")];
const face=(x,y,size=1,angle=0,sleep=false)=>group(x,y,angle,[
  dot(-25,1,6,skin,ink,2),dot(25,1,6,skin,ink,2),
  path("M-25 -6C-25 -35 25 -35 25 -6V5C25 37 -25 37 -25 5Z",skin),
  path("M-26 0Q-34 -28 -7 -31Q23 -37 27 -15L25 0Q19 -2 17 -15Q7 -8 -7 -10L-3 -17Q-12 -10 -21 -9Z",hair,hair,1.8),
  ...(sleep?[line("M-14 0q4 5 8 0M6 0q4 5 8 0",hair,2)]:[dot(-10,0,2.2,hair),dot(10,0,2.2,hair)]),
  dot(-16,7,3.4,"#DB8155"),dot(16,7,3.4,"#DB8155"),line("M-5 12q5 4 10 0",hair,1.9)
],size);
const baby=(x,y,s=1)=>group(x,y,0,[
  path("M-32 -4Q-12 -23 21 -11L43 -5L59 -27Q67 -34 73 -24L62 -3L79 1Q89 6 80 14L42 14L9 19L-33 16Z",skin),
  path("M-37 -3Q-11 -20 21 -12L22 18L-36 17Z",mint),
  path("M22 -11L45 -5L39 16L20 18Z",white),
  face(-54,-5,0.91,-24,true),
  path("M-20 0Q-8 13 8 3Q17 0 16 7Q15 12 -2 15Q-19 17 -25 8",skin,ink,2)
],s);
const tray=(filled)=>[
  ...base(),rect(47,83,206,39,13,teal),rect(101,91,98,26,5,glass,white,1.6),
  line(filled?"M116 104h11m7 0h11":"M126 98h9v12h-9zM140 110h.1M147 98h9v12h-9z",green,2),
  line("M168 98v12m0-4 6-5m-4 3 5 6M185 101v10q0 5-7 2m7-11q-8-4-8 3t8 3",white,1.7),
  path("M26 59Q62 67 150 67T274 59Q269 88 225 88H75Q32 88 26 59Z",white),
  line("M41 74Q150 86 259 74",mint,4),
  ...(filled?[baby(148,47,1.08),arrow(53,38,0,23),arrow(245,38,180,23)]:[arrow(143,80,90,40),...check(220,40)])
];
const thermo=(x,y,a=0,s=1)=>group(x,y,a,[
  rect(0,-3,73,6,3,"#93B4BE",ink,2),
  path("M23 -5L58 -10Q65 -18 76 -18H160Q181 -17 181 0T160 18H76Q65 18 58 10L23 5Z",white),
  rect(74,-13,61,26,5,glass),dot(155,0,7,teal),
  line("M84 0h8m6 0h8",green,3),dot(113,-5,2,null,green,1.7),line("M126 -6Q118 -9 118 0T126 6",green,2.2)
],s);
const underarm=(closed)=>[
  path("M108 137L110 89Q113 72 130 71L139 65H159L178 72Q193 75 192 93L190 137",skin),
  path("M125 76Q149 101 172 76L178 85L178 137H115L118 87Z",teal),
  line("M121 80Q150 107 176 80",mint,4),face(149,44,1.06),
  path("M119 75Q105 78 102 105L101 128Q111 140 120 128L126 92",skin),
  ...(closed?[thermo(178,89,19,0.56)]:[]),
  closed?path("M179 73Q195 75 195 99L198 128Q191 142 179 132L174 87",skin):
    path("M179 73Q206 67 222 40Q226 28 237 34Q249 38 239 52Q217 86 188 91",skin),
  ...(closed?[]:[thermo(183,92,13,0.56)]),
  ...(closed?[arrow(208,76,180,40),ping(263,59)]:[arrow(199,93,145,30),dot(185,91,6,null,orange,2.8)])
];
const clock=(x,y)=>group(x,y,0,[rect(-9,-51,18,11,3,teal),dot(0,0,41,white,ink,3),dot(0,0,33,null,mint,4),
  line("M0 -33V-28M0 28V33M-33 0H-28M28 0H33",ink,3.5),line("M0 -21V1L16 9",orange,4),dot(0,0,4,ink)]);
const chest=(inward)=>[
  path("M135 12V24Q132 31 107 34Q84 38 78 72L66 122H87L105 69Q107 93 102 132H198Q193 93 195 69L213 122H234L222 72Q216 38 193 34Q168 31 165 24V12",skin),
  line("M150 41V84M118 56q32 9 64 0M116 68q34 9 68 0M114 80q36 9 72 0",skin2,2.5),
  path("M106 99Q150 80 194 99L195 113Q150 94 105 113Z",gold,orange,1.8),
  dot(150,122,2,skin2),
  ...(inward?[arrow(116,103,0,61),arrow(184,103,180,61)]:[arrow(55,103,180,61),arrow(245,103,0,61)]),
  line("M114 42Q123 45 135 42M165 42Q177 45 186 42",skin2,2)
];
const monitor=(reading)=>[
  ...base(),rect(54,14,192,111,22,teal),rect(62,21,176,96,17,white),rect(71,31,158,74,9,glass),
  rect(78,39,81,42,5,null,reading?gold:teal,3),
  line("M95 47q-8-4-8 1q0 2 5 3q6 2 3 6q-3 3-9 0M100 61V49m0 1q8-4 8 4t-8 3M119 46q-9 0-9 6t6 7q6 0 6-7t-6-6M125 55q5-5 5 0l-5 6h6",green,1.8),
  line("M138 59l10-13",green,2),dot(139,48,1.7,null,green,1.6),dot(147,57,1.7,null,green,1.6),
  line("M100 70h11m9 0h11",green,3.5),
  line("M177 59V46h4q9 0 5 6q-2 2-9 2M192 59V46h4q9 0 5 6q-2 2-9 2m5 0 6 5M177 70h9m8 0h9","#B6CCCF",2),
  line("M80 96h10q5-24 10-4l6-3 5 7h15q5-24 10-4l6-3 5 7h15q5-24 10-4l6-3 5 7h15q5-24 10-4l6-3 5 7",green,2),
  ...(reading?[arrow(76,57,0,49)]:[arrow(73,95,0,44),...check(253,96)])
];
const clip=(fit)=>[
  ...base(),rect(101,94,128,23,10,teal),rect(112,86,102,13,5,glass),
  path("M20 62Q62 53 103 54H182Q211 54 211 71Q211 90 184 90L20 97",skin),
  path("M166 55Q190 54 202 61L195 65H165Z","#F5C5A5",skin2,1.5),
  line("M70 62q-7 11 0 20m6-19q-6 10 0 17",skin2,2),
  group(224,53,fit?0:10,[rect(-119,-26,124,23,10,white),rect(-112,-6,101,10,5,glass),
    rect(-93,-31,51,5,2,teal),rect(-69,0,17,6,2,orange,null)]),
  rect(213,33,24,84,10,teal),dot(225,73,6,white),
  ...(fit?[line("M164 58V88",orange,3),dot(164,92,5,gold),...check(264,36)]:
    [arrow(127,73,0,38)])
];
const listening=[face(131,67,1.6),ping(189,72),line("M230 85q-3-33 24-24q13 7 0 22q-8 5-8 15q-5 11-14 2M236 78q0-17 13-9q5 7-6 14",ink,3.5)];
const art={
  probe:clip(false),align:clip(true),signal:monitor(false),oxygen:monitor(true),
  armpit:underarm(false),hold:underarm(true),degrees:[...base(),thermo(35,74,-4,1.2),arrow(178,42,90,25),ping(263,68)],
  zero:tray(false),weigh:tray(true),kilograms:[...base(),rect(61,26,178,85,17,teal),rect(72,36,156,65,10,glass),line("M93 70h12m14 0h12m11 0h12",green,5),line("M176 48v36m0-13 16-15m-10 10 11 18M216 57v28q0 13-20 6m20-32q-19-8-19 12t19 8",green,3.3),arrow(245,71,180),...check(53,30)],
  calm:[...base(),rect(31,92,238,27,13,white),baby(148,73,1.34)],
  rise:[...base(),rect(31,92,238,27,13,white),baby(148,73,1.34),line("M112 54q28-13 61-3",teal,4),arrow(142,20,-90,21)],
  timer:[clock(121,76),rect(185,24,60,103,10,ink),rect(190,35,50,80,4,white),dot(215,76,17,teal),dot(215,76,8,null,white,2),line("M210 30h10",white,2),arrow(265,75,180,21)],
  outward:chest(false),inward:chest(true),listen:listening,
  awake:[face(129,71,1.8),line("M49 49l15 7m-20 12h19M50 91l14-8",orange,4),ping(190,73)],
  mouth:[face(135,64,1.86),path("M116 86Q136 82 154 86Q136 112 116 86Z","#9C493D",hair,2),solid("M121 90Q135 87 148 90Q137 101 121 90","#ED9E8C"),arrow(158,87,180,50)],
  days:[rect(74,23,152,103,13,white),rect(74,24,152,26,8,teal),line("M104 15v19M196 15v19",ink,6),
    ...[0,1,2,3,4,5,6,7,8,9].map(i=>rect(89+i%5*26,62+Math.floor(i/5)*27,15,14,3,mint,null)),line("M94 69H201",orange,4),dot(94,69,5,orange),dot(201,69,5,orange)],
  extremities:[...base(),baby(150,77,1.32),dot(157,89,15,null,orange,3),dot(239,44,15,null,orange,3),
    arrow(155,67,90,30),arrow(218,39,0,25)],
  movement:[...base(),baby(150,89,1.26),line("M209 39q11-9 23 0M200 30q22-15 41 0M109 49l-6-12M121 47l4-13",teal,3.5)],
  talk:[face(88,89,1.27),face(220,89,1.12),path("M116 17H189Q199 17 199 28V46Q199 55 189 55H146L128 67L131 55H116Q105 55 105 46V28Q105 17 116 17Z",white),...[131,152,173].map(x=>dot(x,36,4,teal))]
};
function draw(p,xml) {
  if(p.items) {
    const inside=p.items.map(c=>draw(c,xml)).join("\n");
    return xml ? `<group android:translateX="${p.x}" android:translateY="${p.y}" android:rotation="${p.angle}" android:scaleX="${p.scale}" android:scaleY="${p.scale}">${inside}</group>` :
      `<g transform="translate(${p.x} ${p.y}) rotate(${p.angle}) scale(${p.scale})">${inside}</g>`;
  }
  return xml ? `<path android:pathData="${p.d}" android:fillColor="${p.fill||"#00000000"}" android:strokeColor="${p.stroke||"#00000000"}" android:strokeWidth="${p.w}" android:strokeLineCap="round" android:strokeLineJoin="round"/>` :
    `<path d="${p.d}" fill="${p.fill||"none"}" stroke="${p.stroke||"none"}" stroke-width="${p.w}" stroke-linecap="round" stroke-linejoin="round"/>`;
}
for(const [name,paths] of Object.entries(art)) {
  const scene=[rect(0,0,300,144,14,light,null),...paths];
  writeFileSync(`${web}/${name}.svg`,`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 144" width="300" height="144">\n${scene.map(p=>draw(p,false)).join("\n")}\n</svg>\n`);
  writeFileSync(`${android}/exam_${name}.xml`,`<vector xmlns:android="http://schemas.android.com/apk/res/android" android:width="300dp" android:height="144dp" android:viewportWidth="300" android:viewportHeight="144">\n${scene.map(p=>draw(p,true)).join("\n")}\n</vector>\n`);
}
const guides = JSON.parse(readFileSync("frontend/src/screens/parts/examVisuals.json", "utf8"));
let data = `package org.saans.check

// Generated by tools/exam-art.mjs from frontend/src/screens/parts/examVisuals.json.
internal data class GuideFrame(val image: Int, val hi: String, val en: String)
internal val examGuides = mapOf(
`;
for (const [field, frames] of Object.entries(guides)) {
  data += `    "${field}" to listOf(\n`;
  for (const {image: name, hi, en} of frames) {
    if (!art[name] || !hi || !en) throw Error(field);
    data += `        GuideFrame(R.drawable.exam_${name}, ${JSON.stringify(hi)}, ${JSON.stringify(en)}),\n`;
  }
  data += "    ),\n";
}
writeFileSync("mobile/app/src/main/java/org/saans/check/ExamGuideData.kt", data + ")\n");
