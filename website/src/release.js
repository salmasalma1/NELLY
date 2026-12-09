/* ═══════════════════════════════════════════════════════════
   Release details shown on the download page.
   Fill these in when the first installer is built; until then
   the page says the installer is not published yet.
   ═══════════════════════════════════════════════════════════ */

export const RELEASE = {
  version: null,     // e.g. '0.1.0'
  date: null,        // e.g. '2027-01-15'
  windowsUrl: null,  // direct link to the installer (.exe or .msix)
  storeUrl: null,    // Microsoft Store listing, if published there
  sizeLabel: null,   // e.g. '180 MB'
  notes: [],         // short lines for "What's new"
};

/* null shows "To be confirmed" until it is measured. */
export const REQUIREMENTS = [
  ['Operating system', 'Windows, 64-bit'],
  ['Display scaling', '100%, 125% or 150%'],
  ['Microphone', 'Needed for voice control; typing works without one'],
  ['Memory', null],
  ['Graphics', null],
  ['Disk space', null],
];
