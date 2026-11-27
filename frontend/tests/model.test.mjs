import {test} from "node:test"
import assert from "node:assert/strict"
import {differences,display,environmentLabel,environments,looksLikeCredential} from "../src/model.ts"
test("new plain settings accept ordinary text and reject recognizable credentials before drafting",()=>{
  for(const value of ["https://inventory.internal/v2", "rollout wave two", "eu-west-2"]) {
    assert.equal(looksLikeCredential(value),false)
  }
  for(const value of ["https://user:example@internal.test","Bearer example",'{"api_key":"example"}',"aB3".repeat(12)]) {
    assert.equal(looksLikeCredential(value),true)
  }
})
test("draft operations preserve types, mask protected fields, and ignore unchanged references",()=>{
  const base=[{name:"INT",data:{kind:"plain",value:80}},{name:"DSN",data:{kind:"protected"}},{name:"A",data:{kind:"plain",value:"a"}}]
  const draft=[{name:"INT",data:{kind:"plain",value:81}},base[1],{name:"PASSWORD",data:{kind:"secret",secret:"mine",key:"db"}}]
  assert.deepEqual(differences(base,draft),[{name:"A",action:"remove"},{name:"INT",action:"update",data:{kind:"plain",value:81}},{name:"PASSWORD",action:"add",data:draft[2].data}])
  assert.equal(display(base[1].data),"Protected literal")
  assert.deepEqual(differences(base,base),[])
})

test("env conversion previews booleans and integers as text and keeps protected values masked",async()=>{
  const {forEnvList}=await import("../src/model.ts")
  const result=forEnvList([{name:"A",data:{kind:"plain",value:3}},{name:"B",data:{kind:"plain",value:false}},
    {name:"C",data:{kind:"protected"}}])
  assert.deepEqual(result.map(v=>v.data),[{kind:"plain",value:"3"},{kind:"plain",value:"false"},{kind:"protected"}])
})

test("prod labels the master environment while environment identifiers stay usable for selection",()=>{
  const app={targets:["dev","staging","master","master-preview"].map(environment=>({environment}))}
  assert.deepEqual(environments(app).map(value=>[value,environmentLabel(value)]),[
    ["dev","dev"],["staging","staging"],["master","prod"],["master-preview","master-preview"]
  ])
})
