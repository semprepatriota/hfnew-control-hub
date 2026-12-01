import assert from 'node:assert/strict';
import test from 'node:test';

import {
  advanceCursor,
  normalizeWord,
  spokenWords,
  tokenizeScript,
  wordsMatch,
} from '../src/modules/teleprompter/voiceMatch.mjs';

const SCRIPT = `Olá pessoal, sejam bem-vindos ao canal.
Hoje eu vou mostrar como criar um vídeo incrível em poucos minutos.

Antes de começar, deixe seu like e se inscreva no canal.`;

test('normalizeWord removes accents, punctuation and case', () => {
  assert.equal(normalizeWord('Vídeo,'), 'video');
  assert.equal(normalizeWord('BEM-VINDOS!'), 'bemvindos');
  assert.equal(normalizeWord('...'), '');
});

test('tokenizeScript keeps paragraphs and global word indexes', () => {
  const { paragraphs, words } = tokenizeScript(SCRIPT);
  assert.equal(paragraphs.length, 3);
  assert.equal(words[0].display, 'Olá');
  assert.equal(words[0].norm, 'ola');
  assert.equal(paragraphs[1][0].index, 6);
  assert.equal(words.at(-1).display, 'canal.');
});

test('wordsMatch tolerates small recognition differences', () => {
  assert.ok(wordsMatch('video', 'video'));
  assert.ok(wordsMatch('video', 'videos'));
  assert.ok(wordsMatch('inscreva', 'increva'));
  assert.ok(!wordsMatch('de', 'do'));
  assert.ok(!wordsMatch('canal', 'como'));
});

test('cursor follows the speaker forward', () => {
  const { words } = tokenizeScript(SCRIPT);
  let cursor = 0;
  cursor = advanceCursor(words, spokenWords('olá pessoal sejam'), cursor);
  assert.equal(cursor, 3);
  cursor = advanceCursor(words, spokenWords('olá pessoal sejam bem-vindos ao canal hoje eu vou'), cursor);
  assert.equal(words[cursor - 1].norm, 'vou');
});

test('cursor ignores speech that does not match the script', () => {
  const { words } = tokenizeScript(SCRIPT);
  assert.equal(advanceCursor(words, spokenWords('pizza de calabresa gelada'), 5), 5);
});

test('ambiguous repeated words resolve to the nearest position ahead', () => {
  const { words } = tokenizeScript(SCRIPT);
  const cursor = advanceCursor(words, spokenWords('se inscreva no canal'), 20);
  assert.equal(cursor, words.length);
});

test('speaker repeating an earlier sentence moves the cursor back', () => {
  const { words } = tokenizeScript(SCRIPT);
  const cursor = advanceCursor(words, spokenWords('hoje eu vou mostrar'), 16);
  assert.equal(words[cursor - 1].norm, 'mostrar');
});

test('a single word cannot jump far from the cursor', () => {
  const { words } = tokenizeScript(SCRIPT);
  assert.equal(advanceCursor(words, spokenWords('canal'), 12), 12);
});
