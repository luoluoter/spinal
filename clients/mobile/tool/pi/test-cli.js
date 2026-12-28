// Optional: node test-cli.js /absolute/path/to/pi (official 1.10.0 npm CLI).
// Use isolated credentials and a local OpenAI-compatible fixture.
import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {once} from "node:events";
import http from "node:http";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const cli = process.argv[2];
assert.ok(cli && path.isAbsolute(cli));
const server = http.createServer(async (req,res) => {
  let body = "";
  for await (const bytes of req) body += bytes;
  const {model,messages,tools} = JSON.parse(body);
  assert.equal(model, "glm-5.3");
  assert.match(JSON.stringify(messages.at(-1)), /黑色背景/);
  assert.equal(tools?.length ?? 0, 0);
  res.writeHead(200,{"Content-Type":"text/event-stream"});
  for (const chunk of [
    {delta:{role:"assistant",content:"paper black"},finish_reason:null},
    {delta:{},finish_reason:"stop"}
  ]) {
    res.write("data: "+JSON.stringify({id:"fixture",object:"chat.completion.chunk",model,
      choices:[{index:0,...chunk}]})+"\n\n");
  }
  res.end("data: [DONE]\n\n");
});
server.listen(0, "127.0.0.1");
await once(server, "listening");
const dir = fs.mkdtempSync(path.join(os.tmpdir(),"ink-pi-"));
try {
  for (const provider of ["zai-coding-cn","zai"]) {
    const baseUrl = "http://127.0.0.1:"+server.address().port+"/v1";
    fs.writeFileSync(path.join(dir,"models.json"),JSON.stringify({providers:{[provider]:{baseUrl}}}));
    const child = spawn(process.execPath,[cli,"--print","--no-session","--no-tools","--no-mcp",
      "--no-extensions","--no-context-files","--no-skills","--no-prompt-templates",
      "--provider",provider,"--model","glm-5.3"],{
      cwd:dir, timeout:15000,env:{PATH:process.env.PATH,HOME:dir,PI_CODING_AGENT_DIR:dir,
        ZAI_CODING_CN_API_KEY:"dummy",ZAI_API_KEY:"dummy"}
    });
    let output="";
    child.stdout.on("data",bytes=>output+=bytes);
    child.stderr.pipe(process.stderr);
    child.stdin.end("画一个黑色背景");
    const [code] = await once(child,"close");
    assert.equal(code,0);
    assert.equal(output.trim(),"paper black");
    console.log(provider,"passed");
  }
} finally {
  server.close();
  fs.rmSync(dir,{recursive:true,force:true});
}
