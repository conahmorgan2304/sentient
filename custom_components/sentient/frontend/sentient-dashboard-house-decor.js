/* Extra decorative pieces, all non-controllable. The editor and 3D renderer
 * use the same ordinary furniture blocks, footprint, rotation and materials. */
export const NEW_DECOR = ["sidetable","aquarium","standingmirror","workbench","toolchest","raisedplanter","rabbitrun","dogkennel","sandpit","gardenfountain"];
export const NEW_OUTDOORS = ["raisedplanter","rabbitrun","dogkennel","sandpit","gardenfountain"];
export function decor({box,bit,tin,STUFF:{OAK,DARK,CLOTH,LINEN,WHITE,STEEL,GLASS,LEAF,CLAY,WATER,STONE,RED,GOLD}}) {
  const feet=(w,d,h,stuff=OAK)=>[.04,.88].flatMap(x=>[.04,.88].map(z=>box(w*x,0,d*z,w*(x+.08),h,d*(z+.08),.9,stuff)));
  const handles=(w,d,y)=>bit(w*.38,y,d*.955,w*.62,y+.025,d*.99,1.4,STEEL);
  const rim=(w,d,lo,hi,stuff)=>[
    box(0,lo,0,w*.08,hi,d,1,stuff),box(w*.92,lo,0,w,hi,d,1,stuff),
    box(w*.08,lo,0,w*.92,hi,d*.08,1,stuff),box(w*.08,lo,d*.92,w*.92,hi,d,1,stuff)];
  const tier=(w,d,y,r,h,stuff)=>tin(w/2,d/2,Math.min(w,d)*r,y,y+h,1.1,stuff);
  return {
    sidetable:["Side table",.5,.5,(w,d)=>[...feet(w,d,.51),box(0,.51,0,w,.56,d,1.2,OAK),
      box(w*.06,.16,d*.06,w*.94,.19,d*.94,.94,OAK),bit(w*.1,.56,d*.18,w*.55,.58,d*.6,1.05,LINEN)]],
    aquarium:["Aquarium",.9,.42,(w,d)=>[
      box(w*.03,0,d*.03,w*.97,.58,d*.97,.9,DARK),box(0,.58,0,w,.64,d,1.12,OAK),
      box(w*.03,.64,d*.04,w*.97,.69,d*.96,.95,STONE),box(w*.06,.69,d*.06,w*.94,1.04,d*.94,1.05,WATER),
      ...rim(w,d,.64,.68,GLASS),...rim(w,d,1.04,1.09,GLASS),
      ...[.15,.47,.76].flatMap((x,i)=>[bit(w*x,.69,d*.15,w*(x+.05),.84+i*.045,d*.23,1.15,LEAF),
       bit(w*x,.88+i*.045,d*.941,w*(x+.11),.92+i*.045,d*.956,1.35,i===1?RED:GOLD)])]],
    standingmirror:["Standing mirror",.55,.34,(w,d)=>[
      box(w*.06,0,d*.08,w*.94,.045,d*.9,1,OAK),
      box(w*.12,.04,d*.1,w*.2,.34,d*.73,.9,DARK),box(w*.8,.04,d*.1,w*.88,.34,d*.73,.9,DARK),
      box(0,.18,d*.1,w,1.56,d*.23,1.15,OAK),bit(w*.05,.23,d*.23,w*.95,1.51,d*.255,1.45,STEEL),
      bit(w*.22,.31,d*.255,w*.27,1.43,d*.26,1.6,WHITE)]],
    workbench:["Workbench",1.35,.65,(w,d)=>[
      ...feet(w,d,.87,STEEL),box(0,.87,0,w,.94,d,1.12,OAK),box(w*.08,.2,d*.08,w*.92,.25,d*.9,.9,STEEL),
      box(w*.02,.94,0,w*.98,1.35,d*.07,.9,STONE),
      ...Array.from({length:6},(_,i)=>bit(w*(.12+i*.14),1.06,d*.07,w*(.15+i*.14),1.25,d*.1,1.2,STEEL)),
      box(w*.1,.25,d*.12,w*.36,.45,d*.68,1,RED),box(w*.71,.94,d*.12,w*.93,1.1,d*.5,.85,STEEL)]],
    toolchest:["Tool chest",.65,.45,(w,d)=>[
      ...[.14,.86].flatMap(x=>[.14,.86].map(z=>tin(w*x,d*z,Math.min(w,d)*.07,0,.08,.85,GLASS))),
      box(0,.08,0,w,.79,d*.94,1.08,RED),box(0,.79,0,w,.835,d,1.15,GLASS),
      ...[.12,.28,.44,.6].flatMap(y=>[bit(w*.04,y,d*.94,w*.96,y+.135,d*.96,.86,RED),handles(w,d,y+.07)])]],
    raisedplanter:["Raised planter",1.2,.65,(w,d)=>[
      ...feet(w,d,.32,DARK),box(0,.32,0,w,.37,d,.9,OAK),...rim(w,d,.37,.79,OAK),
      bit(w*.08,.37,d*.08,w*.92,.715,d*.92,.85,DARK),
      ...[.24,.5,.76].flatMap(x=>[.3,.7].map(z=>tin(w*x,d*z,Math.min(w,d)*.11,.715,.89,1.15,LEAF,.62)))]],
    rabbitrun:["Rabbit run",1.8,1.1,(w,d)=>[
      ...rim(w,d,0,.085,OAK),...rim(w,d,.84,.91,OAK),
      ...[0,.94].flatMap(x=>[0,.94].map(z=>box(w*x,0,d*z,w*(x+.06),.91,d*(z+.06),1,OAK))),
      ...Array.from({length:9},(_,i)=>[0,.98].map(z=>bit(w*(i+.3)/9,.085,d*z,w*(i+.38)/9,.84,d*(z+.014),1.15,STEEL))).flat(),
      ...Array.from({length:6},(_,i)=>[0,.98].map(x=>bit(w*x,.085,d*(i+.3)/6,w*(x+.014),.84,d*(i+.38)/6,1.15,STEEL))).flat(),
      ...[.25,.5,.75].flatMap(p=>[bit(w*p,.85,0,w*(p+.014),.875,d,1.1,STEEL),bit(0,.85,d*p,w,.875,d*(p+.014),1.1,STEEL)])]],
    dogkennel:["Dog kennel",.95,1.1,(w,d)=>[
      box(0,0,0,w,.09,d,.95,OAK),box(0,.09,0,w,.73,d*.08,.85,OAK),
      box(0,.09,0,w*.08,.73,d,.9,OAK),box(w*.92,.09,0,w,.73,d,.9,OAK),
      box(0,.09,d*.92,w*.26,.73,d,1,OAK),box(w*.74,.09,d*.92,w,.73,d,1,OAK),
      box(w*.26,.55,d*.92,w*.74,.73,d,1,OAK),
      ...Array.from({length:8},(_,i)=>{const x=i/8,h=.74+.24*(1-Math.abs((x+.0625)*2-1));return box(w*x,h,0,w*(x+.125),h+.045,d,1.02,RED);})]],
    sandpit:["Sandpit",1.25,1.25,(w,d)=>[
      box(w*.07,0,d*.07,w*.93,.065,d*.93,1.05,GOLD),...rim(w,d,0,.22,OAK),
      ...[.03,.82].flatMap(x=>[.03,.82].map(z=>box(w*x,.22,d*z,w*(x+.15),.27,d*(z+.15),1.2,OAK))),
      tin(w*.65,d*.53,Math.min(w,d)*.1,.065,.18,1.2,RED,.8),
      bit(w*.35,.07,d*.36,w*.39,.09,d*.62,1.05,STEEL)]],
    gardenfountain:["Garden fountain",.85,.85,(w,d)=>[
      tier(w,d,0,.44,.09,STONE),tier(w,d,.09,.48,.16,STONE),tier(w,d,.25,.38,.018,WATER),
      tier(w,d,.27,.12,.31,STONE),tier(w,d,.58,.32,.1,STONE),tier(w,d,.68,.26,.018,WATER),
      tier(w,d,.7,.07,.16,STONE),tier(w,d,.86,.035,.13,WATER),tier(w,d,.99,.065,.035,WATER)]],
  };
}
