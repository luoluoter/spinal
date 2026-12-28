import assert from "node:assert/strict";
import {design} from "./entry.js";
const input={prompt:"反色",source:"paper white"};
let steps=[];
const output=await design(input,async (kind,data)=>{
  steps.push(kind);
  if(kind==="compile") return data==="paper black" ? "" : "颜色无效";
  if(data.length===2) return "paper blue";
  assert.equal(data.at(-1).content,"颜色无效");
  return "```ink\npaper black\n```";
});
assert.equal(output,"paper black");
assert.deepEqual(steps,["model","compile","model","compile"]);
await assert.rejects(design(input,async()=>"bad"),/两次/);
await assert.rejects(design(input,async()=>"ERROR"),/静态/);

// Execute the actual release asset without Node globals, as in Android WebView.
import vm from 'node:vm';
import fs from 'node:fs';
const events=[];
const web=vm.createContext({structuredClone,performance,BodyInk:{postMessage:json=>events.push(JSON.parse(json))}});
vm.runInContext(fs.readFileSync(new URL('../../assets/ink_pi.js',import.meta.url),'utf8'),web);
assert.equal(events.shift().kind,'ready');
const done=web.draw(input);
await new Promise(r=>setImmediate(r));
assert.equal(events.shift().kind,'model');
web.reply('paper white\nrect 0 0 20 20 black');
await new Promise(r=>setImmediate(r));
assert.equal(events.shift().kind,'compile');
web.reply('');
await done;
assert.equal(events.shift().kind,'done');

const plan = await design({...input,brain:true},async(kind,data)=>{
  if(kind==='model'){
    assert.match(data[0].content,/特异大脑/);
    return '{"action":"inventory"}';
  }
  assert.equal(kind,'plan');
  return '';
});
assert.equal(JSON.parse(plan).action,'inventory');

const rgb = await design({prompt:"夜空",source:"paper 123456",lcd:true},async(kind,data)=>{
  if(kind==="compile")return "";
  assert.match(data[0].content,/320×172/);
  assert.doesNotMatch(data[0].content,/800×480/);
  return "paper 000033";
});
assert.equal(rgb,"paper 000033");
