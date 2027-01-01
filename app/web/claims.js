/* What an insurer's desk looks for in a discharge summary, and the patient's details from an ABHA card.
   The list follows the standard discharge summary of the insurance regulator (IRDAI), as published by TPAs.
   It only reports: it never adds a diagnosis, changes a fact or chooses a code. */
const norm = t => String(t || '').toLowerCase().replace(/[^\p{L}\p{N}.]+/gu, ' ').trim();
const ok = (c, ...k) => c.facts.filter(f => f.state === 'ok' && k.includes(f.section));
const said = (c, ...k) => ok(c, ...k).map(f => `${f.label} ${f.value}`).join(' ; ');
const stay = (c, re) => ok(c, 'stay').find(f => re.test(norm(f.label)))?.value || '';
/* the first date in a text, as [year, month, day] */
export function dateOf(t) {
  const m = /(?<!\d)(\d{1,2})\s*[\/.-]\s*(\d{1,2})\s*[\/.-]\s*(\d{4}|\d{2})(?!\d)/.exec(t || ''); if (!m) return null;
  const d = [+m[3] + (+m[3] < 100 ? 2000 : 0), +m[2], +m[1]], x = new Date(Date.UTC(d[0], d[1] - 1, d[2]));
  return x.getUTCMonth() === d[1] - 1 && x.getUTCDate() === d[2] ? d : null;
}
const day = d => d && Date.UTC(d[0], d[1] - 1, d[2]) / 864e5;
/* the time in a text, as [hour, minute] */
export function timeOf(t) {
  let m = /(?<![\d\/.-])(\d{1,2})[:.](\d{2})(?![\d]|\s*[.\/-]\s*\d)\s*([ap])?\.?\s*m?\b/i.exec(t || '') || /(?<![\d\/.-])(\d{1,2})()\s*([ap])\.?\s*m\b/i.exec(t || ''); if (!m) return null;
  let h = +m[1]; const n = +(m[2] || 0); if (m[3] && h > 12) return null; if (m[3]) h = h % 12 + (/p/i.test(m[3]) ? 12 : 0);
  return h < 24 && n < 60 ? [h, n] : null;
}
export const admitted = c => stay(c, /admi|^doa/), left = c => stay(c, /discharge|^dod/) || c.identity.dod || '';
const withoutDate = t => String(t || '').replace(/\d{1,2}\s*[\/.-]\s*\d{1,2}\s*[\/.-]\s*\d{2,4}/g, ' ');
export const inTime = c => timeOf(c.identity.doatime) || timeOf(withoutDate(admitted(c))), outTime = c => timeOf(c.identity.dodtime) || timeOf(withoutDate(left(c)));

/* ---- ICD-10: suggestions only, from the words of the confirmed diagnosis */
const ICD = new Map(`O80.9=normal delivery|normal vaginal delivery|spontaneous vaginal delivery|nvd|svd|ftnd; O82.0=elective lscs|elective caesarean|elective cesarean; O82.1=emergency lscs|emergency caesarean|emergency cesarean|em lscs; O82.9=lscs|caesarean section|cesarean section; O34.2=previous lscs|prev lscs|previous caesarean|previous cesarean; O13=gestational hypertension|pregnancy induced hypertension|pih; O14.9=preeclampsia|pre eclampsia; O15.9=eclampsia; O24.4=gestational diabetes|gdm; O42.9=premature rupture of membranes|prelabour rupture of membranes|prom|pprom; O41.0=oligohydramnios|oligoamnios; O40=polyhydramnios; O36.5=intrauterine growth restriction|fetal growth restriction|iugr|fgr; O32.1=breech presentation|breech; O48=post dated pregnancy|postdated pregnancy|prolonged pregnancy; O00.9=ectopic pregnancy; O02.1=missed abortion|missed miscarriage; O03.4=incomplete abortion|incomplete miscarriage; O44.1=placenta praevia with bleeding|placenta previa with bleeding; O99.0=anaemia in pregnancy|anemia in pregnancy|anaemia complicating pregnancy; O30.0=twin pregnancy|twin gestation; O21.0=hyperemesis gravidarum; O72.1=postpartum haemorrhage|postpartum hemorrhage|pph; Z30.2=tubectomy|tubal ligation|sterilisation|sterilization; K35.8=acute appendicitis; K36=recurrent appendicitis|chronic appendicitis|subacute appendicitis; K40.9=inguinal hernia; K42.9=umbilical hernia|paraumbilical hernia; K43.2=incisional hernia; K80.2=cholelithiasis|gallstones|gall stones|gallbladder stones|gall bladder calculi|calculus gall bladder; K80.0=acute calculous cholecystitis|cholelithiasis with acute cholecystitis|calculous acute cholecystitis; K81.0=acute cholecystitis; K81.1=chronic cholecystitis; K85.9=acute pancreatitis; K86.1=chronic pancreatitis; K56.6=intestinal obstruction|bowel obstruction; K26.5=duodenal ulcer perforation|perforated duodenal ulcer|duodenal perforation; K64.9=haemorrhoids|hemorrhoids|piles; K60.2=anal fissure|fissure in ano; K60.3=fistula in ano|anal fistula; K61.0=perianal abscess|anal abscess; L05.9=pilonidal sinus; N43.3=hydrocele; I86.1=varicocele; I83.9=varicose veins; N47=phimosis; N20.0=renal calculus|renal calculi|kidney stone|renal stone; N20.1=ureteric calculus|ureteric stone|ureteral stone; N40=benign prostatic hyperplasia|benign prostatic hypertrophy|bph; L03.9=cellulitis; E04.9=goitre|goiter; C73=thyroid cancer|carcinoma thyroid|ca thyroid; C50.9=breast cancer|carcinoma breast|ca breast; C16.9=gastric cancer|carcinoma stomach|ca stomach; D24=fibroadenoma; D17.9=lipoma; S09.9=head injury; T30.0=burns; E11.9=type 2 diabetes mellitus|type ii diabetes mellitus|type 2 dm|type ii dm|t2dm; E10.9=type 1 diabetes mellitus|type 1 dm|t1dm; E14.1=diabetic ketoacidosis|dka; I10=hypertension|systemic hypertension|essential hypertension|htn; I21.9=myocardial infarction|stemi|nstemi; I20.0=unstable angina; I25.9=ischaemic heart disease|ischemic heart disease|coronary artery disease|cad|ihd; I50.9=heart failure|cardiac failure|ccf; I48.9=atrial fibrillation; I63.9=ischaemic stroke|ischemic stroke|cerebral infarction|cerebral infarct; I61.9=intracerebral haemorrhage|intracerebral hemorrhage|haemorrhagic stroke|hemorrhagic stroke; I64=cerebrovascular accident|stroke|cva; G40.9=epilepsy|seizure disorder; J44.9=chronic obstructive pulmonary disease|copd; J45.9=bronchial asthma|asthma; J18.0=bronchopneumonia; J18.9=pneumonia|community acquired pneumonia; J22=lower respiratory tract infection|lrti; J06.9=upper respiratory tract infection|urti; J21.9=bronchiolitis; J90=pleural effusion; A97.2=severe dengue|dengue shock syndrome; A97.9=dengue|dengue fever; B50.9=falciparum malaria; B51.9=vivax malaria; B54=malaria; A01.0=typhoid|enteric fever; A75.3=scrub typhus; A09.9=acute gastroenteritis|gastroenteritis; N39.0=urinary tract infection|uti; N10=acute pyelonephritis; N17.9=acute kidney injury|acute renal failure|aki; N18.9=chronic kidney disease|ckd; N04.9=nephrotic syndrome; K74.6=cirrhosis of liver|liver cirrhosis|cirrhosis; K70.3=alcoholic cirrhosis; D64.9=anaemia|anemia; D50.9=iron deficiency anaemia|iron deficiency anemia; E03.9=hypothyroidism; E05.9=hyperthyroidism|thyrotoxicosis; A41.9=sepsis|septicaemia|septicemia; K21.9=gerd|gastroesophageal reflux disease; K29.7=gastritis; U07.1=covid 19|covid19; T63.0=snake bite|snakebite; T60.0=organophosphate poisoning|op poisoning|organophosphorus poisoning; S72.0=fracture neck of femur|neck of femur fracture|femoral neck fracture; S72.1=intertrochanteric fracture|trochanteric fracture; S72.3=fracture shaft of femur|femoral shaft fracture|shaft of femur fracture; S82.2=fracture shaft of tibia|tibial shaft fracture|shaft of tibia fracture; S52.4=both bones forearm fracture|fracture both bones forearm; S52.5=colles fracture|distal radius fracture|fracture distal radius; S42.0=clavicle fracture|fracture clavicle; S42.3=humerus shaft fracture|fracture shaft of humerus; M17.9=osteoarthritis knee|knee osteoarthritis; M51.2=intervertebral disc prolapse|disc prolapse|ivdp; D25.9=uterine fibroid|fibroid uterus|leiomyoma uterus|fibroid; N93.9=abnormal uterine bleeding|aub; N92.0=menorrhagia; N81.4=uterovaginal prolapse|uterine prolapse; N83.2=ovarian cyst; N73.9=pelvic inflammatory disease; N80.9=endometriosis; C53.9=carcinoma cervix|ca cervix|cervical cancer; H26.9=cataract; J35.0=chronic tonsillitis; J34.2=deviated nasal septum; J32.9=chronic sinusitis; P59.9=neonatal jaundice|neonatal hyperbilirubinaemia|neonatal hyperbilirubinemia; L40.9=psoriasis`.split('; ').flatMap(e => { const [code, names] = e.split('='); return names.split('|').map(n => [n, code]); }));
/* longer names that contain one from the list but mean something else */
for (const n of 'portal hypertension|pulmonary hypertension|intracranial hypertension|ocular hypertension|white coat hypertension|aspiration pneumonia|ventilator associated pneumonia|heat stroke|orbital cellulitis|pelvic cellulitis|haemolytic anaemia|hemolytic anemia|sickle cell anaemia|sickle cell anemia|aplastic anaemia|aplastic anemia|megaloblastic anaemia|megaloblastic anemia|neonatal sepsis|puerperal sepsis|congenital cataract|traumatic cataract|dengue haemorrhagic fever|dengue hemorrhagic fever|alcoholic gastritis|cerebral malaria|tubercular pleural effusion|tb pleural effusion|malignant pleural effusion|congenital hypothyroidism|cardiac asthma'.split('|')) ICD.set(n, '');
const NAMES = [...ICD.keys()].sort((a, b) => b.length - a.length);
export function suggest(c) {
  const out = new Map(), all = ok(c, 'diagnosis'), text = all.length ? all : ok(c, 'admdx');
  const pregnant = ok(c, 'obstetric').length > 0 || /\b(primi|gravida|g\d ?p\d|weeks? (of )?gestation|pregnan|lscs|delivery)/.test(norm(said(c, 'diagnosis', 'admdx', 'procedures')));
  for (const f of text) {
    const raw = ' ' + f.value.toLowerCase().replace(/r\s*\/\s*o\b/g, ' ruleout ').replace(/h\s*\/\s*o\b/g, ' historyof ').replace(/\?/g, ' ruleout ').replace(/[,;\n]|\.(?= |$)/g, ' | ').replace(/[^\p{L}\p{N}.|]+/gu, ' ').replace(/\.(?!\d)/g, ' ').replace(/ +/g, ' ') + ' ';
    let rest = raw;
    for (const n of NAMES) {
      const i = rest.indexOf(` ${n} `); if (i < 0) continue;
      const before = rest.slice(Math.max(0, i - 22), i); rest = rest.slice(0, i + 1) + '#'.repeat(n.length) + rest.slice(i + 1 + n.length);
      let code = ICD.get(n); if (!code || /(ruleout|historyof|history of|rule out|\bno|\bnot|no evidence of)( \w+)?$/.test(before)) continue;
      if (/^K4[023]/.test(code) && /obstruct|strangulat|gangren|bilateral|irreducible/.test(raw)) continue;
      if (/^E1[01]\.9/.test(code) && /neuropath|nephropath|retinopath|foot|ketoacid|dka|gangren/.test(raw)) continue;
      if (code === 'E14.1') code = /type (2|ii)|t2dm/.test(raw) ? 'E11.1' : /type (1|i)\b|t1dm/.test(raw) ? 'E10.1' : code;
      if (pregnant && /^D[56]/.test(code)) code = 'O99.0'; else if (pregnant && /^(E1|I10|E0|N39)/.test(code)) continue;      // pregnancy has codes of its own
      if (!out.has(code)) out.set(code, {code, name: n, general: /\.9$|^(I64|B54|J22|T30)/.test(code)});
    }
  }
  const have = new Set(codes(c.identity.icd)); return [...out.values()].filter(x => !have.has(x.code)).slice(0, 6);
}
export const codes = t => [...new Set(String(t || '').toUpperCase().match(/\b[A-Z]\d{2}(?:\.\d{1,2})?\b/g) || [])];

/* ---- the claim check */
export const scheme = c => !!c.identity.pmjay || /pm.?jay|ayushman/i.test(c.identity.payer || '');
const INJURY = /\b(rta|road traffic|assault|burns?|poison\w*|hanging|stab\w*|gun ?shot|fall from|head injury|snake ?bite|electrocut\w*|drown\w*)\b/;
export function claimCheck(c) {
  const id = c.identity, row = (label, have, fix, field) => ({label, ok: !!have, fix, field}), has = (...k) => ok(c, ...k).length > 0;
  const habits = /\b(alcohol\w*|tobacco|smok\w*|beedi|bidi|gutk\w*|pan masala|substance|habits?|addict\w*|teetotal\w*)\b/.test(norm(said(c, 'past', 'exam', 'family')));
  const spell = /\d+\s*(h|hrs?|hours?|days?|d|weeks?|wks?|months?|mon|years?|yrs?|\/7|\/12|\/52)\b|\bsince\b|\b(one|two|three|four|five|six|seven|few|a) (hour|day|week|month|year)/;
  const ill = ok(c, 'complaints'), mlc = id.mlc || stay(c, /mlc|medico/), injured = INJURY.test(norm(said(c, 'diagnosis', 'admdx', 'complaints')));
  const rows = [
    row('Patient name', id.name, 'Fill in the name'), row('Mobile number', id.mobile, 'Scan the ABHA card, or type it', 'mobile'), row('IP number', id.ipno, 'Fill in the IP number'),
    row('Consultant and department', id.consultant && id.dept, 'Open Department and doctors'), row('Consultant’s registration number', id.regno, 'Typed once, then kept for the next case', 'regno'),
    row('Admission date and time', dateOf(admitted(c)) && inTime(c), dateOf(admitted(c)) ? 'The time is missing' : 'The full admission date is missing', 'doatime'),
    row('Discharge date and time', dateOf(left(c)) && outTime(c), dateOf(left(c)) ? 'The time is missing' : 'The full discharge date is missing', 'dodtime'),
    row('Diagnosis at admission', has('admdx'), 'Add it from the case sheet'), row('Final diagnosis', has('diagnosis'), 'Add it from the case sheet'), row('ICD-10 code', codes(id.icd).length, 'Choose the code', 'icd'),
    row('Complaints, with how long', ill.length && ill.some(f => spell.test(norm(`${f.label} ${f.value}`)) || f.date), ill.length ? 'How long is not written' : 'Add them from the case sheet'),
    row('Examination at admission', has('exam'), 'Add it from the case sheet'), row('Alcohol, tobacco or other habits', habits, 'Write what the sheet says, even if none'), row('Past history', has('past'), 'Add it from the case sheet'),
    row('Key investigations', has('investigations'), 'Add lab reports or results'), row('Course in the hospital', has('course') || c.course?.trim(), 'Add the daily notes'), row('Advice at discharge', has('advice'), 'Add it from the case sheet')];
  if (injured) rows.push(row('Medico-legal (MLC) number', mlc, 'This looks like an injury or poisoning. Write the number, or “Not an MLC”', 'mlc'));
  if (scheme(c)) {                                                // the format in Annexure 3 of the scheme's claims manual
    const operated = ok(c, 'procedures');
    rows.push(row('PM-JAY ID', id.pmjay, 'Copy it from the card', 'pmjay'), row('PM-JAY case ID', id.pmcase, 'From the scheme’s portal', 'pmcase'), row('Package booked', id.package, 'The same as in the pre-authorisation', 'package'), row('Patient’s address', id.address, 'Fill it in', 'address'),
      row('Consultant’s qualification', id.qual, 'Typed once, then kept for the next case', 'qual'), row('Hospital address, district and code', id.hosp, 'Typed once, then kept for the next case', 'hosp'), row('Treatment given', has('treatment'), 'Add it from the case sheet'), row('Condition at discharge', has('condition'), 'Add it from the case sheet'),
      row('Date of the next visit', ok(c, 'followup').some(f => dateOf(`${f.date} ${f.value}`)), 'The format asks for a full date'));
    if (operated.length) rows.push(row('Date of the operation', operated.some(f => dateOf(`${f.date} ${f.value}`)), 'Add the date'), row('Operative findings', operated.some(f => /finding/i.test(f.label)), 'Add them from the operation notes'));
  }
  const warn = [], a = dateOf(admitted(c)), d = dateOf(left(c)), at = inTime(c), dt = outTime(c);
  if (a && d && day(d) < day(a)) warn.push('The discharge date is before the admission date.');
  else if (a && d && at && dt) { const h = (day(d) - day(a)) * 24 + dt[0] - at[0] + (dt[1] - at[1]) / 60; if (h < 0) warn.push('The discharge time is before the admission time.'); else if (h < 24) warn.push(`The stay is under 24 hours (${Math.floor(h)} h). Insurers often ask why admission was needed, unless it is a listed day-care procedure.`); }
  for (const f of ok(c, 'procedures', 'treatment')) { const x = dateOf(f.date); if (x && a && d && day(d) >= day(a) && (day(x) < day(a) || day(x) > day(d))) warn.push(`${f.label || f.value}: dated ${f.date}, outside this stay.`); }
  const sex = norm(stay(c, /^(sex|gender)/))[0], age = +(/\d+/.exec(stay(c, /^age/)) || [])[0], born = dateOf(id.dob);
  if (id.abha_name && id.name && !sameName(id.abha_name, id.name)) warn.push(`The ABHA card says ${id.abha_name}, but this case is for ${id.name}. Insurers return claims when names differ.`);
  if (id.abha_sex && sex && norm(id.abha_sex)[0] !== sex) warn.push('The sex on the ABHA card differs from the case sheet.');
  if (born && a && age && /y|^\s*\d+\s*$/i.test(stay(c, /^age/)) && Math.abs(Math.floor((day(a) - day(born)) / 365.25) - age) > 1) warn.push(`The age on the case sheet (${age}) doesn’t fit the date of birth (${id.dob}).`);
  return {rows, warn, missing: rows.filter(r => !r.ok)};
}
/* same words in any order, allowing initials and a missing surname */
export function sameName(a, b) {
  const w = t => norm(t).replace(/\./g, ' ').split(' ').filter(x => x && !['mr', 'mrs', 'ms', 'dr', 'smt', 'sri', 'shri', 'kum', 'baby', 'of', 'master'].includes(x)), [x, y] = [w(a), w(b)].sort((p, q) => p.length - q.length);
  return x.length > 0 && x.some(t => t.length > 1 && y.includes(t)) && x.every(t => y.some(u => u === t || (t.length === 1 && u[0] === t) || (u.length === 1 && t[0] === u)));
}

/* ---- the QR code on an ABHA card: {"hidn": number, "hid" or "phr": address, name, gender, dob, mobile, …} */
export function abhaFrom(text) {
  let o; try { o = JSON.parse(text); } catch { return null; } if (!o || typeof o !== 'object') return null;
  const s = k => (typeof o[k] === 'string' || typeof o[k] === 'number') ? String(o[k]).trim().slice(0, 200) : '', n = s('hidn').replace(/\D/g, ''), addr = s('hid') || s('phr');
  if (n.length !== 14 && !/^[\w.-]+@[a-z]+$/i.test(addr)) return null;
  const mobile = s('mobile').replace(/\D/g, '').slice(-10), dob = s('dob').replace(/-/g, '/');
  return {abha: n.length === 14 ? n.replace(/(\d{2})(\d{4})(\d{4})(\d{4})/, '$1-$2-$3-$4') : '', abha_addr: /@/.test(addr) ? addr : '', name: s('name'), sex: {M: 'Male', F: 'Female', O: 'Other'}[s('gender').toUpperCase()[0]] || '', dob: dateOf(dob) ? dob : '', mobile: /^[6-9]\d{9}$/.test(mobile) ? mobile : ''};
}
