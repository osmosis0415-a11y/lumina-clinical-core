/* Reads the unit's details, and nothing about the patient, from an earlier discharge summary in Word. */
const LINES = {
  dept: [/^department\s+of\s+(.+)$/i], chief: [/^admitting\s+unit\s+chief\s*[:-]\s*(.+)$/i, /^signature\s+of\s+unit\s+chief\s*[:-]\s*(.+)$/i, /^unit\s+chief\s*[:-]\s*(.+)$/i],
  consultant: [/^admitting\s+consultants?\s*[:-]\s*(.+)$/i, /^signature\s+of\s+consultants?\s*[:-]\s*(.+)$/i, /^consultants?\s*[:-]\s*(.+)$/i],
  pgs: [/^duty\s+post\s*-?\s*graduates?\s*[:-]\s*(.+)$/i], emergency: [/emergency\s+contact\s*(?:no\.?|number)?\s*[:–-]\s*([\d+ ()/-]{6,40})/i],
  explained_by: [/^summary\s+explained\s+by\s*[:-]\s*(.+)$/i], followup: [/^follow\s*-?\s*up\s*[:-]\s*(.+)$/i],
};
export function unitFrom(lines) {
  const clean = lines.map(l => l.replace(/\s+/g, ' ').trim()).filter(Boolean), u = {read: true};
  for (const [k, tries] of Object.entries(LINES)) for (const re of tries) { const m = clean.map(l => re.exec(l)).find(Boolean); if (m) { u[k] = m[1].replace(/\s*\/\s*/g, ' / ').trim().slice(0, 200); break; } }
  u.title = u.dept || '';
  return u;
}
export async function readUnit(file) {
  const stop = () => { throw Error('No unit details were found in that file. Choose a Word (.docx) discharge summary, or type them in.'); };
  if (file.size > 15e6) stop();
  let lines = [];
  try {
    const x = new DOMParser().parseFromString(await (await JSZip.loadAsync(file)).file('word/document.xml').async('string'), 'text/xml');
    lines = [...x.getElementsByTagNameNS('*', 'p')].map(p => [...p.getElementsByTagNameNS('*', 't')].map(t => t.textContent).join(''));
  } catch { stop(); }
  const u = unitFrom(lines);
  return u.dept || u.chief || u.consultant ? u : stop();
}
