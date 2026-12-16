import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { MODELS, buildTimeline, emptyScene, fitFormatToModel, modelFitsFormat, pickerModels, counterPreviewRank } from '../src/modules/top10/timeline.mjs';

test('every ten-number counter set builds the full 10 to 1 timeline',()=>{
  assert.deepEqual(MODELS.map(model=>model.id),['pink3d','film','comic_pop','aqua_badge','space_blue','space_vol2','fer_5_erros']);
  const project={assets:{scene:{duration:1}}};
  for (const model of MODELS.filter(item=>!item.max_rank)) {
    const config={model:model.id,scenes:Array.from({length:10},()=>({...emptyScene(),asset_id:'scene',end:1}))};
    const timeline=buildTimeline(project,config);
    assert.equal(timeline.length,20);
    assert.deepEqual(timeline.filter(item=>item.kind==='counter').map(item=>item.rank),[10,9,8,7,6,5,4,3,2,1]);
    for (const item of timeline.filter(item=>item.kind==='counter')) assert.equal(item.frames,model.frames_by_rank?.[item.rank]||model.frames);
  }
});
test('real source mapping uses the corrected spatial 9 and 4 and does not duplicate the orange 5',()=>{
  const data=JSON.parse(readFileSync(new URL('../deploy/top10/backend/assets/top10/counters/imported-candidates-provenance.json',import.meta.url),'utf8'));
  for (const model of ['comic_pop','aqua_badge','space_blue']) assert.equal(Object.keys(data.models[model]).length,10);
  assert.match(data.models.space_blue['9'].source_file,/\(22\)\.mp4$/);
  assert.match(data.models.space_blue['4'].source_file,/\(21\)\.mp4$/);
  assert.match(data.models.comic_pop['5'].source_file,/\(10\)\.mp4$/);
  assert.match(data.omitted_duplicate,/\(11\)\.mp4$/);
});
test('Espacial Vol 2 has all ten counters from 10 to 1 with 48 frames each',()=>{
  const model=MODELS.find(item=>item.id==='space_vol2');
  assert.equal(model.label,'Espacial Vol 2');
  assert.deepEqual(Object.keys(model.frames_by_rank).map(Number).sort((a,b)=>b-a),[10,9,8,7,6,5,4,3,2,1]);
  assert.ok(Object.values(model.frames_by_rank).every(frames=>frames===48));
  const data=JSON.parse(readFileSync(new URL('../deploy/top10/backend/assets/top10/counters/space-vol2-provenance.json',import.meta.url),'utf8'));
  assert.equal(Object.keys(data.ranks).length,10);
  assert.equal(new Set(Object.values(data.ranks).map(entry=>entry.source_sha256)).size,10);
});
test('Azul e Dourado uses the new set: same model, ten counters of 68 frames, all files replaced',()=>{
  const model=MODELS.find(item=>item.id==='aqua_badge');
  assert.equal(model.label,'Azul e Dourado');
  assert.deepEqual(Object.keys(model.frames_by_rank).map(Number).sort((a,b)=>b-a),[10,9,8,7,6,5,4,3,2,1]);
  assert.ok(Object.values(model.frames_by_rank).every(frames=>frames===68));
  const data=JSON.parse(readFileSync(new URL('../deploy/top10/backend/assets/top10/counters/aqua-badge-v2-provenance.json',import.meta.url),'utf8'));
  assert.equal(new Set(Object.values(data.ranks).map(entry=>entry.source_sha256)).size,10);
  for (const [file,old] of Object.entries(data.previous_output_sha256)) assert.notEqual(data.ranks[String(Number(file.slice(0,2)))].output_sha256,old);
});
test('HQ Laranja is replaced by 5 Erros (FER) in the picker; old projects still see HQ Laranja',()=>{
  const ids=pickerModels('pink3d').map(model=>model.id);
  assert.ok(!ids.includes('comic_pop'));
  assert.ok(ids.includes('fer_5_erros'));
  assert.ok(pickerModels('comic_pop').some(model=>model.id==='comic_pop'));
});
test('5 Erros (FER) has only counters 5 to 1 with 42 frames and fits TOP 5 and TOP 3 only',()=>{
  const model=MODELS.find(item=>item.id==='fer_5_erros');
  assert.equal(model.label,'5 Erros (FER)');
  assert.deepEqual(Object.keys(model.frames_by_rank).map(Number).sort((a,b)=>b-a),[5,4,3,2,1]);
  assert.ok(Object.values(model.frames_by_rank).every(frames=>frames===42));
  assert.equal(modelFitsFormat('fer_5_erros','classic'),false);
  assert.equal(modelFitsFormat('fer_5_erros','anime_5'),true);
  assert.equal(modelFitsFormat('fer_5_erros','top3'),true);
  assert.equal(counterPreviewRank('fer_5_erros','classic'),5);
  assert.equal(counterPreviewRank('fer_5_erros','top3'),3);
  assert.equal(counterPreviewRank('pink3d','classic'),10);
  const data=JSON.parse(readFileSync(new URL('../deploy/top10/backend/assets/top10/counters/fer-5-erros-provenance.json',import.meta.url),'utf8'));
  assert.deepEqual(Object.keys(data.ranks).sort(),['1','2','3','4','5']);
  assert.equal(new Set(Object.values(data.ranks).map(entry=>entry.source_sha256)).size,5);
});
test('choosing 5 Erros on a 10 a 1 project switches it to TOP 5 and the timeline uses only counters 5 to 1',()=>{
  const scenes=Array.from({length:10},()=>({...emptyScene(),asset_id:'scene',end:1}));
  const config=fitFormatToModel({model:'fer_5_erros',format:'classic',counters_enabled:true,scenes});
  assert.equal(config.format,'anime_5');
  const timeline=buildTimeline({assets:{scene:{duration:1}}},config);
  assert.deepEqual(timeline.filter(item=>item.kind==='counter').map(item=>[item.rank,item.frames]),[[5,42],[4,42],[3,42],[2,42],[1,42]]);
  assert.equal(fitFormatToModel({model:'fer_5_erros',format:'top3',counters_enabled:true}).format,'top3');
  assert.equal(fitFormatToModel({model:'fer_5_erros',format:'classic',counters_enabled:false}).format,'classic');
  assert.equal(fitFormatToModel({model:'pink3d',format:'classic',counters_enabled:true}).format,'classic');
});
