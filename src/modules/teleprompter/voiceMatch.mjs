// Voice-follow logic for the teleprompter.
// Pure functions so they can be tested in Node without a browser.

export function normalizeWord(word) {
  return String(word || '')
    .toLowerCase()
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .replace(/[^a-z0-9]/g, '');
}

// Splits the script into paragraphs of words. Every word keeps its original
// text (for display) and a global index (for voice matching).
export function tokenizeScript(text) {
  const paragraphs = [];
  const words = [];
  String(text || '')
    .replace(/\r\n?/g, '\n')
    .split(/\n\s*\n|\n/)
    .forEach((rawParagraph) => {
      const parts = rawParagraph.split(/\s+/).filter(Boolean);
      if (!parts.length) {
        paragraphs.push([]);
        return;
      }
      const paragraph = parts.map((display) => {
        const token = { index: words.length, display, norm: normalizeWord(display) };
        words.push(token);
        return token;
      });
      paragraphs.push(paragraph);
    });
  return { paragraphs, words };
}

export function spokenWords(transcript, limit = 8) {
  return String(transcript || '')
    .split(/\s+/)
    .map(normalizeWord)
    .filter(Boolean)
    .slice(-limit);
}

function editDistanceAtMostOne(a, b) {
  if (Math.abs(a.length - b.length) > 1) return false;
  let i = 0;
  let j = 0;
  let edits = 0;
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) {
      i += 1;
      j += 1;
      continue;
    }
    edits += 1;
    if (edits > 1) return false;
    if (a.length > b.length) i += 1;
    else if (b.length > a.length) j += 1;
    else {
      i += 1;
      j += 1;
    }
  }
  return edits + (a.length - i) + (b.length - j) <= 1;
}

export function wordsMatch(spoken, scripted) {
  if (!spoken || !scripted) return false;
  if (spoken === scripted) return true;
  const shorter = spoken.length < scripted.length ? spoken : scripted;
  const longer = shorter === spoken ? scripted : spoken;
  if (shorter.length >= 4 && longer.startsWith(shorter)) return true;
  if (shorter.length >= 4 && editDistanceAtMostOne(spoken, scripted)) return true;
  return false;
}

// Returns the index of the next word the speaker should read, or `cursor`
// unchanged when the spoken words do not match the script clearly enough.
// `cursor` is the index of the next unread word.
export function advanceCursor(scriptWords, spoken, cursor, options = {}) {
  const total = scriptWords.length;
  const heard = spoken.filter(Boolean);
  if (!total || !heard.length) return cursor;

  const lookBehind = options.lookBehind ?? 12;
  const lookAhead = options.lookAhead ?? 60;
  const start = Math.max(0, cursor - lookBehind);
  const end = Math.min(total - 1, cursor + lookAhead);

  let best = null;
  for (let p = start; p <= end; p += 1) {
    // Align the most recent spoken word with script position p.
    if (!wordsMatch(heard[heard.length - 1], scriptWords[p].norm)) continue;
    let score = 0;
    let scriptPos = p;
    for (let k = heard.length - 1; k >= 0 && scriptPos >= 0; k -= 1) {
      if (wordsMatch(heard[k], scriptWords[scriptPos].norm)) {
        score += 1;
        scriptPos -= 1;
      } else if (scriptPos > 0 && wordsMatch(heard[k], scriptWords[scriptPos - 1].norm)) {
        // The speaker skipped a word.
        score += 0.75;
        scriptPos -= 2;
      }
      // Otherwise the recogniser added or misheard a word: skip it.
    }
    const distance = p + 1 - cursor;
    // Going backwards (the speaker repeated a sentence) needs stronger proof.
    const needed = distance < 0 ? 3 : Math.min(2, heard.length);
    if (score < needed) continue;
    // A single matched word is too weak to justify a long jump ahead.
    if (score < 2 && distance > 4) continue;
    const penalty = Math.abs(distance) * 0.02 + (distance < 0 ? 0.5 : 0);
    const value = score - penalty;
    if (!best || value > best.value) best = { value, next: p + 1 };
  }

  return best ? Math.min(best.next, total) : cursor;
}
