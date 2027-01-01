/* Abnormal results that the diagnosis and course don't mention. Ranges and words come from the Surgery Ward Board (precheck.js).
   Usual adult ranges: a laboratory's own range, pregnancy and childhood differ, so this only asks the doctor to look. */
import {placeOf} from './labpdf.js';
const ranges = {
  CBC: {
    1:{name:"WBC",low:4,high:11,scale:1000,words:["wbc","tlc","leucocyt","leukocyt","leucopen","leukopen","infection","sepsis"]},
    2:{name:"Platelet",low:150,high:450,scale:1000,words:["platelet","thrombocyt"]},
    3:{name:"Hb",low:12,high:17,words:["hb","haemoglobin","hemoglobin","anaemi","anemi","transfus","prbc","blood loss"]},
    5:{name:"PCV",low:36,high:50,words:["pcv","haematocrit","hematocrit","anaemi","anemi"]}
  },
  RFT: {
    1:{name:"Urea",low:15,high:45,words:["urea","renal","kidney","aki","azotemi","dehydrat"]},
    2:{name:"Creatinine",low:0.6,high:1.3,words:["creatinine","renal","kidney","aki","ckd","nephro"]},
    3:{name:"Potassium",low:3.5,high:5.1,words:["potassium","k+","hypokal","hyperkal","kcl"]},
    4:{name:"Sodium",low:135,high:145,words:["sodium","na+","hyponat","hypernat"]}
  },
  LFT: {
    2:{name:"Albumin",low:3.5,high:5.2,words:["albumin","hypoalbumin","nutrition"]},
    5:{name:"Total Bilirubin",low:0.2,high:1.2,words:["bilirubin","jaundice","icterus","hyperbilirubin"]},
    6:{name:"Direct Bilirubin",low:0,high:0.3,words:["bilirubin","jaundice","icterus","obstruct"]},
    7:{name:"AST",low:0,high:40,words:["ast","sgot","transaminase","liver enzyme","deranged lft","hepatitis"]},
    8:{name:"ALT",low:0,high:41,words:["alt","sgpt","transaminase","liver enzyme","deranged lft","hepatitis"]},
    9:{name:"ALP",low:40,high:130,words:["alp","alkaline phosphatase","cholestat","obstruct"]},
    10:{name:"GGT",low:0,high:60,words:["ggt","cholestat","obstruct"]}
  },
  COAG: {
    1:{name:"PT",low:10,high:14.5,words:["pt","prothrombin","coagul","warfarin","acitrom","ffp","vit k","vitamin k"]},
    2:{name:"INR",low:0.8,high:1.25,words:["inr","coagul","warfarin","acitrom","ffp","vit k","vitamin k","anticoagul"]},
    3:{name:"aPTT",low:24,high:38,words:["aptt","ptt","heparin","coagul"]},
    4:{name:"D-Dimer",low:0,high:0.5,words:["d-dimer","d dimer","dvt","embol","thromb"]}
  },
  SUGAR: {
    1:{name:"RBS",low:70,high:160,words:["rbs","sugar","glucose","hyperglyc","hypoglyc","diabet","insulin","dm"]},
    2:{name:"FBS",low:70,high:105,words:["fbs","fasting","sugar","glucose","diabet","dm"]},
    3:{name:"PPBS",low:70,high:145,words:["ppbs","sugar","glucose","diabet","dm"]},
    4:{name:"HbA1c",low:4,high:6.4,words:["hba1c","glycated","diabet","dm","glycaemic","glycemic"]}
  },
  ELECTROLYTES: {
    1:{name:"Chloride",low:98,high:107,words:["chloride","cl-","acidosis","alkalosis","electrolyte"]},
    2:{name:"Calcium",low:8.5,high:10.5,words:["calcium","hypocalc","hypercalc","electrolyte"]},
    3:{name:"Ionized Ca",low:1.12,high:1.32,words:["calcium","ionized","ionised","hypocalc"]},
    4:{name:"Magnesium",low:1.7,high:2.4,words:["magnesium","mg","hypomag","electrolyte"]},
    5:{name:"Phosphorus",low:2.5,high:4.5,words:["phosphorus","phosphate","electrolyte"]},
    6:{name:"Uric Acid",low:2.5,high:7.2,words:["uric acid","gout","hyperuric"]}
  },
  INFLAM: {
    1:{name:"Amylase",low:25,high:115,words:["amylase","pancreatit"]},
    2:{name:"Lipase",low:10,high:70,words:["lipase","pancreatit"]},
    3:{name:"CRP",low:0,high:6,words:["crp","c-reactive","inflammat","infection","sepsis"]},
    4:{name:"ESR",low:0,high:20,words:["esr","inflammat","infection"]},
    5:{name:"Procalcitonin",low:0,high:0.5,words:["procalcitonin","pct","sepsis","infection","antibiotic"]},
    6:{name:"Lactate",low:0.5,high:2.2,words:["lactate","lactic","sepsis","shock","ischemi","ischaemi"]},
    7:{name:"Troponin I",low:0,high:0.04,words:["troponin","trop","mi","cardiac","acs","infarct"]},
    8:{name:"LDH",low:120,high:250,words:["ldh","haemoly","hemoly","malignan"]}
  },
  THYROID: {
    1:{name:"TSH",low:0.4,high:4.5,words:["tsh","thyroid","hypothyroid","hyperthyroid","thyroxine","eltroxin"]}
  },
  LIPID: {
    1:{name:"Total Cholesterol",low:0,high:200,words:["cholesterol","dyslipid","statin","atorvastatin"]},
    2:{name:"Triglycerides",low:0,high:150,words:["triglyceride","dyslipid","pancreatit","statin"]},
    4:{name:"LDL",low:0,high:130,words:["ldl","dyslipid","statin","atorvastatin"]}
  },
  ABG: {
    1:{name:"pH",low:7.35,high:7.45,words:["ph","acidosis","alkalosis","abg"]},
    2:{name:"pCO2",low:35,high:45,words:["pco2","paco2","hypercap","respiratory","abg"]},
    3:{name:"pO2",low:80,high:105,words:["po2","pao2","hypox","oxygen","abg"]},
    4:{name:"HCO3",low:22,high:26,words:["hco3","bicarbonate","acidosis","alkalosis","abg"]}
  },
  SEROLOGY: {
    1:{name:"HIV I & II",qualitative:"reactive",words:["hiv","retroviral","art","seropositive"]},
    2:{name:"HBsAg",qualitative:"reactive",words:["hbsag","hepatitis b","hbv","seropositive"]},
    3:{name:"Anti-HCV",qualitative:"reactive",words:["hcv","hepatitis c","seropositive"]},
    4:{name:"VDRL",qualitative:"reactive",words:["vdrl","syphilis","rpr"]},
    5:{name:"Dengue",qualitative:"reactive",words:["dengue","ns1","febrile"]}
  },
  URINE: {
    1:{name:"Urine Albumin",qualitative:"urine",words:["proteinuria","albuminuria","urine albumin","nephro","uti"]},
    2:{name:"Urine Sugar",qualitative:"urine",words:["glycosuria","urine sugar","diabet","dm"]},
    3:{name:"Urine Ketones",qualitative:"urine",words:["ketone","ketonuria","dka","starvation"]}
  }
};
const when = t => { const m = /(\d{1,2})\D(\d{1,2})(?:\D(\d{2,4}))?/.exec(t || ''); return m ? (+m[3] % 100 || 0) * 1e4 + +m[2] * 100 + +m[1] : 0; };
const mentioned = (words, text) => words.some(w => w.length <= 3 ? new RegExp('(^|[^a-z])' + w.replace(/[+]/g, '\\+') + '([^a-z]|$)').test(text) : text.includes(w));
/* 'low', 'high', 'positive' or '' when it is normal or the unit leaves it unclear */
export function outside(panel, i, raw) {
  const r = ranges[panel]?.[i], t = String(raw); if (!r) return '';
  if (r.qualitative === 'reactive') return !/non|neg|not|\bnr\b/i.test(t) && /reactive|positive|detected/i.test(t) ? 'positive' : '';
  if (r.qualitative) return /^([2-4]\+|positive|present)/i.test(t.trim()) ? 'positive' : '';
  const m = /\d+(?:\.\d+)?/.exec(t.replace(/(\d),(?=\d)/g, '$1')); if (!m) return ''; let v = +m[0];
  const unit = t.slice(t.indexOf(m[0].slice(-1)) + 1).toLowerCase(), name = r.name;
  if (r.scale) { if (/lakh/.test(unit)) v *= 100; else if (v >= r.scale) v /= r.scale; else if (name === 'Platelet' && v < 20 && !/th|t\//.test(unit)) return ''; }      // 2.5 may mean lakh
  else if (/mmol|µmol|umol/.test(unit) && !/Potassium|Sodium|Chloride|HCO3|Lactate|Ionized/.test(name)) return '';
  if (/Troponin|Procalcitonin/.test(name) && !/ng\s*\/\s*ml/.test(unit)) return '';
  if (name === 'D-Dimer' && !/[uµμ]g\s*\/\s*ml|mg\s*\/\s*l\b/.test(unit)) return '';
  if ((name === 'CRP' && /dl/.test(unit)) || (name === 'Hb' && v > 30)) return '';
  return v < r.low ? 'low' : v > r.high ? 'high' : '';
}
/* the latest confirmed value of each test, if it is outside the range and not mentioned: [{id, label, value, side}] */
export function unmentioned(c) {
  const last = new Map();
  for (const f of c.facts) { if (f.section !== 'investigations' || f.state !== 'ok') continue; const at = placeOf(f.label.replace(/^repeat\s+/i, '')); if (at) { const k = at.join(), d = when(f.date), was = last.get(k); if (!was || d >= was.d) last.set(k, {f, at, d}); } }
  const text = [c.course, ...c.facts.filter(f => f.state === 'ok' && ['diagnosis', 'admdx', 'course', 'past', 'procedures', 'condition', 'advice', 'followup'].includes(f.section)).map(f => `${f.label} ${f.value}`)].join(' ').toLowerCase();
  return [...last.values()].map(({f, at}) => ({id: f.id, label: f.label, value: f.value, side: outside(...at, f.value), words: ranges[at[0]]?.[at[1]]?.words || []})).filter(x => x.side && !mentioned(x.words, text)).map(({words, ...x}) => x);
}
