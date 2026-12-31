/** Phrases shown through tr(TABLE[key]). tests/test_phrasebook.py reads every string on the right-hand side. */
export const LEVELS: Record<string, string> = { word: 'Word', phrase: 'Phrase', clause: 'Clause', sentence: 'Sentence', line: 'Line of verse', paragraph: 'Paragraph', section: 'Section', text: 'Whole text' };
export const DECISIONS: Record<string, string> = { open: 'Not decided', accepted: 'Accepted', disputed: 'Disputed', rejected: 'Rejected' };
export const BY: Record<string, string> = { you: 'you', rule: 'a rule', count: 'counted', model: 'a model' };
export const GROUPS: Record<string, string> = { document: 'Text', author: 'Author', corpus: 'Corpus', section: 'First-level section', value: 'Value' };
export const BASES: Record<string, string> = { words: 'per 1,000 words', sentences: 'per 1,000 sentences' };
export const STANCES: Record<string, string> = { for: 'For', against: 'Against', context: 'Context' };
export const CHANGES: Record<string, string> = { same: 'Same', punctuation: 'Only punctuation or spacing', changed: 'Changed', added: 'Only in the second', removed: 'Only in the first' };
export const KINDS: Record<string, string> = { claim: 'Claim', observation: 'Observation', hypothesis: 'Hypothesis', proposal: 'Proposal', thesis: 'Thesis', question: 'Question' };
export const VOICES: Record<string, string> = { researcher: 'Mine', author: "The author's", narrator: "The narrator's", character: "A character's", other: "Someone else's" };
export const RELATIONS: Record<string, string> = { supports: 'supports', objects: 'objects to', depends: 'depends on', replies: 'replies to' };
export const UNDER: Record<string, string> = { supports: 'Supported by', objects: 'Objection', depends: 'Rests on', replies: 'Reply' };
export const CHECKS: Record<string, string> = {
  quotation: 'The quoted words no longer stand at this place', evidence_gone: 'Evidence for this claim is gone', count_changed: 'A count used as evidence has changed',
  rests_on_rejected: 'This accepted claim rests on one you rejected or dispute', bare: 'No evidence yet', no_test: 'The hypothesis does not say what would count against it',
  one_sided: 'Accepted, but no evidence against it is recorded. Did you look?' };
export const MODES: Record<string, string> = { start: 'Beginning of a word (finds ইছামতীর too)', word: 'Whole word', anywhere: 'Anywhere' };
export const EDIT_KINDS: Record<string, string> = { ocr: 'OCR error', typo: 'Typographical error', normalise: 'Spelling normalised', emend: 'Editorial emendation', restore: 'Restored reading', other: 'Other' };
export const SCOPES: Record<string, string> = { here: 'Only here', doc: 'Everywhere in this document', corpus: 'Everywhere in this corpus' };
export const ASSESSMENTS: Record<string, string> = { unassessed: 'Not assessed', tentative: 'Tentative', supported: 'Supported', strong: 'Strong', contested: 'Contested', rejected: 'Rejected' };
export const VERIFICATION: Record<string, string> = { unverified: 'Not verified', checked: 'Checked', corroborated: 'Corroborated', contested: 'Contested', rejected: 'Rejected' };
export const DOMAINS: Record<string, string> = { Literary: 'Literary', Historical: 'Historical', Geographical: 'Geographical', Ecological: 'Ecological', 'Oral / field': 'Oral / field' };
/** Why a rule proposed something. The rest of the reasons are words from the text itself. */
export const WHY: Record<string, string> = { 'a verb of its own': 'a verb of its own', 'one finite verb': 'one finite verb', 'quotation marks': 'quotation marks', 'opens with a dash': 'opens with a dash', 'a question outside speech; keep it only if no answer is expected': 'a question outside speech; keep it only if no answer is expected', 'a year': 'a year' };
