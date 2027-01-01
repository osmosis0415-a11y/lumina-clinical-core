// From the Surgery Ward Board (lab-pdf.js), where the parsing rules are kept and tested.
// Client-side hospital lab PDF parser (pdf.js) supporting all 12 clinical investigation panels:
// CBC, RFT, LFT, Coagulation, Glycaemic, Extended Electrolytes, Pancreatic/Inflammatory/Cardiac,
// Thyroid, Lipid, ABG, Viral/Infectious Serology, and Urine Routine.

const aliases = {
  // CBC
  "wbc count":["CBC",1],"wbc":["CBC",1],"total leucocyte count":["CBC",1],"tlc":["CBC",1],
  "platelet":["CBC",2],"platelet count":["CBC",2],"platelets":["CBC",2],
  "haemoglobin":["CBC",3],"hemoglobin":["CBC",3],"hb":["CBC",3],
  "rbc count":["CBC",4],"rbc":["CBC",4],"pcv":["CBC",5],"haematocrit":["CBC",5],"hematocrit":["CBC",5],
  // RFT
  "urea":["RFT",1],"blood urea":["RFT",1],"creatinine":["RFT",2],"serum creatinine":["RFT",2],
  "potassium":["RFT",3],"serum potassium":["RFT",3],"sodium":["RFT",4],"serum sodium":["RFT",4],
  // LFT
  "total protein":["LFT",1],"albumin":["LFT",2],"serum albumin":["LFT",2],"globulin":["LFT",3],"a/g ratio":["LFT",4],"a:g":["LFT",4],
  "total bilirubin":["LFT",5],"bilirubin total":["LFT",5],"direct bilirubin":["LFT",6],"bilirubin direct":["LFT",6],
  "ast":["LFT",7],"sgot":["LFT",7],"ast (sgot)":["LFT",7],"sgot (ast)":["LFT",7],
  "alt":["LFT",8],"sgpt":["LFT",8],"alt (sgpt)":["LFT",8],"sgpt (alt)":["LFT",8],
  "alp":["LFT",9],"alkaline phosphatase":["LFT",9],"ggt":["LFT",10],"gamma gt":["LFT",10],
  // Coagulation (COAG)
  "pt":["COAG",1],"prothrombin time":["COAG",1],"prothrombin time (pt)":["COAG",1],
  "inr":["COAG",2],"pt inr":["COAG",2],"pt/inr":["COAG",2],"international normalized ratio":["COAG",2],
  "aptt":["COAG",3],"activated partial thromboplastin time":["COAG",3],"ptt":["COAG",3],
  "d-dimer":["COAG",4],"d dimer":["COAG",4],"fibrinogen":["COAG",5],
  // Glycaemic (SUGAR)
  "rbs":["SUGAR",1],"random blood sugar":["SUGAR",1],"random blood glucose":["SUGAR",1],"glucose random":["SUGAR",1],"blood glucose random":["SUGAR",1],
  "fbs":["SUGAR",2],"fasting blood sugar":["SUGAR",2],"fasting blood glucose":["SUGAR",2],"glucose fasting":["SUGAR",2],"blood glucose fasting":["SUGAR",2],
  "ppbs":["SUGAR",3],"post prandial blood sugar":["SUGAR",3],"postprandial blood glucose":["SUGAR",3],"glucose post prandial":["SUGAR",3],
  "hba1c":["SUGAR",4],"glycated haemoglobin":["SUGAR",4],"glycated hemoglobin":["SUGAR",4],"glycosylated hemoglobin":["SUGAR",4],
  // Extended Electrolytes (ELECTROLYTES)
  "chloride":["ELECTROLYTES",1],"serum chloride":["ELECTROLYTES",1],
  "calcium":["ELECTROLYTES",2],"serum calcium":["ELECTROLYTES",2],"total calcium":["ELECTROLYTES",2],
  "ionized calcium":["ELECTROLYTES",3],"ionised calcium":["ELECTROLYTES",3],"ionic calcium":["ELECTROLYTES",3],
  "magnesium":["ELECTROLYTES",4],"serum magnesium":["ELECTROLYTES",4],
  "phosphorus":["ELECTROLYTES",5],"serum phosphorus":["ELECTROLYTES",5],"inorganic phosphorus":["ELECTROLYTES",5],
  "uric acid":["ELECTROLYTES",6],"serum uric acid":["ELECTROLYTES",6],
  // Pancreatic, Inflammatory & Cardiac (INFLAM)
  "amylase":["INFLAM",1],"serum amylase":["INFLAM",1],
  "lipase":["INFLAM",2],"serum lipase":["INFLAM",2],
  "crp":["INFLAM",3],"c-reactive protein":["INFLAM",3],"c reactive protein":["INFLAM",3],"hs-crp":["INFLAM",3],
  "esr":["INFLAM",4],"erythrocyte sedimentation rate":["INFLAM",4],
  "procalcitonin":["INFLAM",5],"pct":["INFLAM",5],
  "lactate":["INFLAM",6],"serum lactate":["INFLAM",6],"arterial lactate":["INFLAM",6],
  "troponin i":["INFLAM",7],"trop i":["INFLAM",7],"hs troponin i":["INFLAM",7],"high sensitivity troponin i":["INFLAM",7],
  "ldh":["INFLAM",8],"lactate dehydrogenase":["INFLAM",8],
  // Thyroid (THYROID)
  "tsh":["THYROID",1],"thyroid stimulating hormone":["THYROID",1],
  "total t3":["THYROID",2],"t3":["THYROID",2],"triiodothyronine":["THYROID",2],
  "total t4":["THYROID",3],"t4":["THYROID",3],"thyroxine":["THYROID",3],
  "free t3":["THYROID",4],"ft3":["THYROID",4],
  "free t4":["THYROID",5],"ft4":["THYROID",5],
  // Lipid (LIPID)
  "total cholesterol":["LIPID",1],"cholesterol":["LIPID",1],"serum cholesterol":["LIPID",1],
  "triglycerides":["LIPID",2],"serum triglycerides":["LIPID",2],"tg":["LIPID",2],
  "hdl":["LIPID",3],"hdl cholesterol":["LIPID",3],
  "ldl":["LIPID",4],"ldl cholesterol":["LIPID",4],
  "vldl":["LIPID",5],"vldl cholesterol":["LIPID",5],
  // ABG
  "ph":["ABG",1],"arterial ph":["ABG",1],
  "pco2":["ABG",2],"paco2":["ABG",2],
  "po2":["ABG",3],"pao2":["ABG",3],
  "hco3":["ABG",4],"bicarbonate":["ABG",4],"actual bicarbonate":["ABG",4],
  "base excess":["ABG",5],"be":["ABG",5],
  "spo2":["ABG",6],"sao2":["ABG",6],"so2":["ABG",6],
  // Viral & Infectious Serology (SEROLOGY)
  "hiv":["SEROLOGY",1],"hiv 1 & 2":["SEROLOGY",1],"hiv i & ii":["SEROLOGY",1],"hiv 1 and 2":["SEROLOGY",1],"anti hiv":["SEROLOGY",1],"hiv antibodies":["SEROLOGY",1],
  "hbsag":["SEROLOGY",2],"hepatitis b surface antigen":["SEROLOGY",2],"australia antigen":["SEROLOGY",2],
  "anti-hcv":["SEROLOGY",3],"anti hcv":["SEROLOGY",3],"hcv":["SEROLOGY",3],"hepatitis c antibody":["SEROLOGY",3],
  "vdrl":["SEROLOGY",4],"rpr":["SEROLOGY",4],
  "dengue":["SEROLOGY",5],"dengue ns1":["SEROLOGY",5],"dengue ns1 antigen":["SEROLOGY",5],"dengue igm":["SEROLOGY",5],
  // Urine Routine (URINE)
  "urine albumin":["URINE",1],"urine protein":["URINE",1],
  "urine sugar":["URINE",2],"urine glucose":["URINE",2],
  "urine ketones":["URINE",3],"ketone bodies":["URINE",3],"urine ketone":["URINE",3],
  "urine pus cells":["URINE",4],"pus cells":["URINE",4],
  "urine rbc":["URINE",5],"urine red blood cells":["URINE",5]
};

const unitlessKeys = new Set(["COAG:2", "LFT:4", "ABG:1", "ABG:5"]);
const qualitativePanels = new Set(["SEROLOGY", "URINE"]);
const qualitativePattern = /^(non[-\s]?reactive|reactive|negative|positive|not\s+detected|detected|nil|absent|present|trace|[1-4]\+|\d+(?:\s*-\s*\d+)?\s*(?:cells)?\/hpf|occasional|plenty)/i;

const specimenTag = /\(\s*(?:(?:EDTA|WHOLE|HEPARIN|CITRATE|FLUORIDE|ARTERIAL|VENOUS|SPOT|RANDOM|FASTING)\s+)?(?:BLOOD|SERUM|PLASMA|URINE|CSF|FLUID|SWAB|SPUTUM|STOOL)\s*\)/gi;
const hasSpecimenTag = /\(\s*(?:(?:EDTA|WHOLE|HEPARIN|CITRATE|FLUORIDE|ARTERIAL|VENOUS|SPOT|RANDOM|FASTING)\s+)?(?:BLOOD|SERUM|PLASMA|URINE|CSF|FLUID|SWAB|SPUTUM|STOOL)\s*\)/i;
const unitPattern = /^(?:Thousands\s*\/\s*cu\s*\.?\s*mm|mil\s*\/\s*cu\s*\.?\s*mm|mm\s*\/\s*(?:1st\s*)?hr|cells\s*\/\s*hpf|\/hpf|mg\s*\/\s*dL|mg\s*\/\s*L|g\s*\/\s*dL|g\s*\/\s*L|gm%|ug\s*\/\s*dL|µg\s*\/\s*dL|ng\s*\/\s*mL|ng\s*\/\s*dL|pg\s*\/\s*mL|uIU\s*\/\s*mL|µIU\s*\/\s*mL|mIU\s*\/\s*L|mmol\s*\/\s*L|mEq\s*\/\s*L|IU\s*\/\s*L|U\s*\/\s*L|U\s*\/\s*mL|mmHg|kPa|seconds|sec|s(?=\s|$)|ratio|%)(?=\s|$)/i;
const standaloneUnitPattern = /^(?:Thousands\s*\/\s*cu\s*\.?\s*mm|mil\s*\/\s*cu\s*\.?\s*mm|mm\s*\/\s*(?:1st\s*)?hr|cells\s*\/\s*hpf|\/hpf|mg\s*\/\s*dL|mg\s*\/\s*L|g\s*\/\s*dL|g\s*\/\s*L|gm%|ug\s*\/\s*dL|µg\s*\/\s*dL|ng\s*\/\s*mL|ng\s*\/\s*dL|pg\s*\/\s*mL|uIU\s*\/\s*mL|µIU\s*\/\s*mL|mIU\s*\/\s*L|mmol\s*\/\s*L|mEq\s*\/\s*L|IU\s*\/\s*L|U\s*\/\s*L|U\s*\/\s*mL|mmHg|kPa|seconds|sec|ratio|%)$/i;
const wrappedUnitPairs = [
  [/^(?:Thousands|mil)\s*\/\s*cu\.?$/i, /^\.?\s*mm$/i, (a, b) => a.replace(/\.$/, "") + "." + b.replace(/^\.?\s*/, "")],
  [/^(?:Thousands|mil)\s*\/$/i, /^cu\s*\.?\s*mm$/i, (a, b) => a.replace(/\s+/g, "") + b.replace(/\s+/g, "")],
  [/^(?:mg|g|ug|µg|ng)\s*\/$/i, /^dL$/i, (a, b) => a.replace(/\s+/g, "") + b],
  [/^(?:ng|pg|uIU|µIU|U)\s*\/$/i, /^mL$/i, (a, b) => a.replace(/\s+/g, "") + b],
  [/^(?:mmol|mEq|IU|U|mIU|mg|g)\s*\/$/i, /^L$/i, (a, b) => a.replace(/\s+/g, "") + b]
];
const normalizeIp = value => String(value || "").toUpperCase().replace(/\s+/g,"").replace(/^(?:IP)+(?=\d)/,"");

export function parseReport(text) {
  const raw = String(text || "");
  if (!raw.trim()) return {uhid:"", ip:"", rows:[], ambiguous:0, reason:"scanned"};
  text = raw.replace(specimenTag, "(SPECIMEN)");
  const draws = [...text.matchAll(/\bCollected\s+on\s*:\s*(\d{2})[\/-](\d{2})[\/-](\d{4})(?:\s*\/\s*(\d{2}:\d{2}))?/gi)];
  const distinctDates = new Set(draws.map(match => [match[3], match[2], match[1]].join("-")));
  const distinctTimes = new Set(draws.map(match => match[4]).filter(Boolean));
  const rawIPs = [...text.matchAll(/\bIP\s*(?:NO\.?|NUMBER)[ \t]*:[ \t]*((?:IP[ \t]*)*[A-Z]*[0-9][A-Z0-9-]*)\b/gi)];
  const distinctIPs = new Set(rawIPs.map(match => normalizeIp(match[1])));
  const rawUHIDs = [...text.matchAll(/\bUHID(?:\s*(?:NO\.?|NUMBER))?[ \t]*:[ \t]*([A-Z0-9-]+)\b/gi)];
  const distinctUHIDs = new Set(rawUHIDs.map(match => match[1].toUpperCase()));
  if (distinctIPs.size > 1 || distinctUHIDs.size > 1) {
    return {uhid:"", ip:"", rows:[], ambiguous:1, reason:"id-conflict"};
  }
  const uhid = rawUHIDs[0]?.[1] || "";
  const ip = rawIPs[0]?.[1] || "";
  if (distinctDates.size > 1 || distinctTimes.size > 1) {
    return {uhid, ip, rows:[], ambiguous:1, reason:"multi-draw"};
  }
  const collected = draws.find(match => match[4]) || draws[0];
  let date = "";
  if (collected) {
    const iso = [collected[3], collected[2], collected[1]].join("-");
    const time = new Date(iso);
    if (!Number.isNaN(time.getTime()) && time.toISOString().slice(0,10) === iso) date = iso;
  }
  const groups = new Map();
  const seen = new Map();
  const ambiguous = new Set();
  for (const line of text.split("\n")) {
    const trimmed = line.trim();
    const specIdx = trimmed.indexOf("(SPECIMEN)");
    if (specIdx < 0) continue;
    const label = trimmed.slice(0, specIdx).replace(/^\*?\s*/, "").replace(/-\s*$/, "").trim().toLowerCase();
    const mapping = Object.hasOwn(aliases, label) ? aliases[label] : null;
    if (!mapping) continue;
    const [panel, index] = mapping;
    const rest = trimmed.slice(specIdx + "(SPECIMEN)".length).trim();
    const key = panel + ":" + index;
    let value = "";
    if (qualitativePanels.has(panel)) {
      const q = rest.match(qualitativePattern);
      if (q) value = q[0].replace(/\s+/g, " ").trim();
    }
    if (!value) {
      const numMatch = rest.match(/^([<>+-]?(?:\d+\.\d+|\d+))\s*(?:[↑↓*]|[HL](?=\s|$))?\s*(.*)$/i);
      if (!numMatch) continue;
      const unit = numMatch[2].match(unitPattern)?.[0];
      if (!unit && !unitlessKeys.has(key)) continue;
      value = unit
        ? numMatch[1] + " " + unit.replace(/\s*\/\s*/g, "/").replace(/\s*\.\s*/g, ".").trim()
        : numMatch[1];
    }
    if (seen.has(key) && seen.get(key) !== value) ambiguous.add(key);
    seen.set(key, value);
    if (!groups.has(panel)) groups.set(panel, {panel, date, time:collected?.[4] || "", values:{}});
    groups.get(panel).values[index] = value;
  }
  for (const key of ambiguous) {
    const [panel, index] = key.split(":");
    delete groups.get(panel).values[index];
  }
  const rows = [...groups.values()].filter(group => Object.keys(group.values).length);
  return {uhid, ip, rows, ambiguous:ambiguous.size, reason:rows.length ? "" : "unsupported"};
}

const lineText = line => line.items.slice().sort((a,b) => a.x - b.x).map(item => item.text).join(" ");
const minX = line => Math.min(...line.items.map(item => item.x));
const hasSpecimenWithoutValue = text => {
  const tagged = text.replace(specimenTag, "(SPECIMEN)");
  return /\(SPECIMEN\)\s*$/i.test(tagged.trim());
};
const startsWithResult = text =>
  (/^[<>+-]?(?:\d+\.\d+|\d+)(?:\s|$)/.test(text.trim()) || qualitativePattern.test(text.trim())) &&
  !hasSpecimenTag.test(text);

export function pageText(items) {
  const positioned = items.filter(item => item.str?.trim() && item.transform).map(item => ({
    x:item.transform[4], y:item.transform[5], text:item.str.trim()
  })).sort((a,b) => b.y - a.y || a.x - b.x);
  const lines = [];
  for (const item of positioned) {
    const line = lines.at(-1);
    if (line && line.y - item.y <= 3.5) line.items.push(item);
    else lines.push({y:item.y, items:[item]});
  }
  for (let i = 0; i < lines.length - 1; i++) {
    const upper = lines[i], lower = lines[i + 1];
    if (!upper.items.length || !lower.items.length || upper.y - lower.y > 8) continue;
    const upperText = lineText(upper), lowerText = lineText(lower);
    if (hasSpecimenWithoutValue(upperText) && startsWithResult(lowerText) && minX(lower) > minX(upper) + 20) {
      upper.items.push(...lower.items);
      lower.items = [];
    } else if (hasSpecimenWithoutValue(lowerText) && startsWithResult(upperText) && minX(upper) > minX(lower) + 20) {
      lower.items.push(...upper.items);
      upper.items = [];
    }
  }
  const active = lines.filter(line => line.items.length);
  for (let i = 0; i < active.length - 1; i++) {
    const line = active[i], following = active[i + 1];
    if (!line.items.length || !following.items.length || line.y - following.y > 20) continue;
    let stitched = false;
    for (const [prefixRe, tailRe, join] of wrappedUnitPairs) {
      const split = line.items.find(item => prefixRe.test(item.text));
      if (!split) continue;
      const tail = following.items.find(item => Math.abs(item.x - split.x) <= 24 && tailRe.test(item.text));
      if (!tail) continue;
      split.text = join(split.text, tail.text);
      following.items = following.items.filter(item => item !== tail);
      stitched = true;
      break;
    }
    if (!stitched && line.y - following.y <= 18) {
      const nextText = lineText(following).trim();
      const curText = lineText(line);
      if (standaloneUnitPattern.test(nextText) && /\(SPECIMEN\)\s*[<>+-]?(?:\d+\.\d+|\d+)\s*(?:[↑↓*]|[HL])?$/i.test(curText.replace(specimenTag, "(SPECIMEN)").trim())) {
        line.items.push(...following.items);
        following.items = [];
      }
    }
  }
  return active.filter(line => line.items.length).map(lineText).join("\n");
}

/* pdf.js is part of the app, loaded only when a PDF is opened. Nothing is sent anywhere */
let engine;
const pdfEngine = () => engine ??= import('./pdf.min.js').then(pdf => { pdf.GlobalWorkerOptions.workerSrc = new URL('./pdf.worker.min.js', import.meta.url).href; return pdf; }).catch(e => { engine = undefined; throw e; });
export async function readPdf(file) {
  if (file.size > 15 * 1024 * 1024) throw new Error("PDF exceeds the 15 MB limit.");
  const pdf = await pdfEngine();
  const load = pdf.getDocument({data:new Uint8Array(await file.arrayBuffer()),isEvalSupported:false,enableXfa:false});
  try {
    const doc = await load.promise;
    if (doc.numPages > 25) throw new Error("Use PDFs with up to 25 pages.");
    const pages = [];
    for (let n=1;n<=doc.numPages;n++) pages.push(pageText((await (await doc.getPage(n)).getTextContent()).items));
    return parseReport(pages.join("\n"));
  } finally { await load.destroy(); }
}

const NAMES = {
  CBC: ["WBC", "Platelets", "Hb", "RBC", "PCV"], RFT: ["Urea", "Creatinine", "Potassium", "Sodium"],
  LFT: ["Total protein", "Albumin", "Globulin", "A:G", "Total bilirubin", "Direct bilirubin", "AST", "ALT", "ALP", "GGT"],
  COAG: ["PT", "INR", "APTT", "D-dimer", "Fibrinogen"], SUGAR: ["RBS", "FBS", "PPBS", "HbA1c"],
  ELECTROLYTES: ["Chloride", "Calcium", "Ionised calcium", "Magnesium", "Phosphorus", "Uric acid"],
  INFLAM: ["Amylase", "Lipase", "CRP", "ESR", "Procalcitonin", "Lactate", "Troponin I", "LDH"], THYROID: ["TSH", "T3", "T4", "FT3", "FT4"],
  LIPID: ["Total cholesterol", "Triglycerides", "HDL", "LDL", "VLDL"], ABG: ["ABG pH", "pCO2", "pO2", "HCO3", "Base excess", "ABG SpO2"],
  SEROLOGY: ["HIV", "HBsAg", "HCV", "VDRL", "Dengue"], URINE: ["Urine protein", "Urine sugar", "Urine ketones", "Urine pus cells", "Urine RBC"]
};
/* a parsed report as Lumina's results: [{label, value, date}] */
export const results = report => report.rows.flatMap(row => Object.entries(row.values).map(([i, value]) => ({label:NAMES[row.panel][i - 1], value, date:row.date.split("-").reverse().join("/")})));
/* which test a label means, as [panel, number] */
export function placeOf(label) {
  const k = String(label || "").toLowerCase().trim();
  for (const [panel, names] of Object.entries(NAMES)) { const i = names.findIndex(n => n.toLowerCase() === k); if (i >= 0) return [panel, i + 1]; }
  return Object.hasOwn(aliases, k) ? aliases[k] : null;
}
