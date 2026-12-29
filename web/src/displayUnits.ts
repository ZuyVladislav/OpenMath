const RU_UNIT_MAP: Array<[RegExp, string]> = [
  [/\bkN\*m\b/g, "кН·м"],
  [/\bN\*m\b/g, "Н·м"],
  [/\bkN\/m\b/g, "кН/м"],
  [/\bN\/mm\b/g, "Н/мм"],
  [/\bkg\/m\^3\b/g, "кг/м³"],
  [/\bkg\/m³\b/g, "кг/м³"],
  [/\bMPa\b/g, "МПа"],
  [/\bGPa\b/g, "ГПа"],
  [/\bkPa\b/g, "кПа"],
  [/\bPa\b/g, "Па"],
  [/\bkN\b/g, "кН"],
  [/\bMN\b/g, "МН"],
  [/\bN\b/g, "Н"],
  [/\bcm\^4\b/g, "см⁴"],
  [/\bcm\^3\b/g, "см³"],
  [/\bcm\^2\b/g, "см²"],
  [/\bmm\^4\b/g, "мм⁴"],
  [/\bmm\^2\b/g, "мм²"],
  [/\bm\^2\b/g, "м²"],
  [/\bm\^3\b/g, "м³"],
  [/\bm\^4\b/g, "м⁴"],
  [/\bmm\b/g, "мм"],
  [/\bcm\b/g, "см"],
  [/\bkm\b/g, "км"],
  [/\bkg\b/g, "кг"],
  [/\brad\/s\b/g, "рад/с"],
  [/\brpm\b/g, "об/мин"],
  [/\bdeg\b/g, "град"],
  [/\bkW\b/g, "кВт"],
  [/\bMW\b/g, "МВт"],
  [/\bW\b/g, "Вт"],
  [/\bHz\b/g, "Гц"],
  [/\bkHz\b/g, "кГц"],
  [/\bhour\b/g, "ч"],
  [/\bmin\b/g, "мин"],
  [/\bm\b/g, "м"],
  [/\bs\b/g, "с"],
];

export function localizeDisplayUnit(rawUnit: string, isRu: boolean): string {
  if (!rawUnit || !isRu) return rawUnit;
  let s = rawUnit.replace(/[*⋅]/g, "·");
  for (const [re, ru] of RU_UNIT_MAP) {
    s = s.replace(re, ru);
  }
  return s;
}
