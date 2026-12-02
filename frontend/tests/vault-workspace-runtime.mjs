// Actual Server Actions with a loopback FastAPI adapter, no live credentials.
import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { randomUUID } from "node:crypto";
const [origin, branch, workspace, user, role] = process.argv.slice(2);
assert.match(origin,/^http:\/\/127\.0\.0\.1:\d+$/);
const dataModule = source => "data:text/javascript,"+encodeURIComponent(source);
class TestApiError extends Error {constructor(status,detail){super(String(detail));this.status=status;this.technicalMessage=String(detail);}}
globalThis.__VaultApiError=TestApiError;
let fault="";
const posts=[];
globalThis.__vaultApi=async (path,opts={})=>{
  assert.ok(path.startsWith("/vault/"));
  if(opts.method==="POST"){posts.push({path,body:JSON.parse(opts.body)});if(fault==="before"){fault="";throw Error("simulated loss before dispatch");}}
  const response=await fetch(origin+path,{...opts,headers:{"Content-Type":"application/json"}});
  const payload=await response.json();
  if(!response.ok)throw new TestApiError(response.status,payload.detail);
  if(opts.method==="POST"&&fault==="after"){fault="";throw Error("simulated lost response after real commit");}
  return payload;
};
globalThis.__vaultContext={me:{user:{id:user}},workspace:{workspace_id:workspace,role,is_demo:false}};
const modules=new Map([
  ["next/cache",dataModule("export const revalidatePath=()=>{}")],
  ["@/lib/tia/api",dataModule("export const tiaRequest=(...args)=>globalThis.__vaultApi(...args);export const TiaApiError=globalThis.__VaultApiError")],
  ["@/lib/tia/workspace",dataModule("export const getAppContext=async()=>globalThis.__vaultContext")],
  ["@/lib/action-feedback",new URL("../src/lib/action-feedback.ts",import.meta.url).href],
  ["@/lib/format",dataModule("export const formatMoney=(n,c)=>n+' '+c")],
]);
registerHooks({resolve(specifier,context,next){return modules.has(specifier)?{url:modules.get(specifier),shortCircuit:true}:next(specifier,context)}});
const a=await import(new URL("../src/app/(dashboard)/vault-actions.ts",import.meta.url).href);
const scope=workspace+":"+user;
const form=(fields)=>{const f=new FormData();for(const [k,v] of Object.entries({vault_scope:scope,idempotency_key:randomUUID(),...fields}))f.set(k,String(v));return f};
const call=(action,f)=>action({notice:null,error:null},f);
const ok=async (action,f)=>{const r=await call(action,f);assert.ok(r.notice,JSON.stringify(r));assert.equal(r.error,null);return r};
const api=globalThis.__vaultApi;
const balance=async()=>{const data=await api("/vault/reception");assert.equal(data.length,1);assert.ok(!("bank_minor" in data[0])&&! ("cash_minor" in data[0]));return data[0].balance_minor};
assert.equal(await balance(),0);
const funding=form({kind:"reception",branch_id:branch,amount:"100.00",note:"Synthetic funding"});
fault="after";assert.equal((await call(a.recordVaultFunding,funding)).outcome,"uncertain");assert.equal(await balance(),10000);
await ok(a.recordVaultFunding,funding);assert.deepEqual(posts[0],posts[1]);assert.equal(await balance(),10000);
const expense=form({branch_id:branch,amount:"12.00",description:"Synthetic expense"});
fault="before";assert.equal((await call(a.recordReceptionExpense,expense)).outcome,"uncertain");assert.equal(await balance(),10000);
await ok(a.recordReceptionExpense,expense);assert.equal(await balance(),8800);
fault="after";assert.equal((await call(a.recordReceptionExpense,expense)).outcome,"uncertain");assert.equal(await balance(),8800);
await ok(a.recordReceptionExpense,expense);assert.equal(await balance(),8800);
const bad=await call(a.recordReceptionExpense,form({branch_id:branch,amount:"999.00",description:"Overbalance"}));assert.equal(bad.outcome,"rejected");
const stale=form({branch_id:branch,expected_balance_minor:10000});
const before=posts.length;const staleResult=await call(a.transferReceptionBalance,stale);assert.equal(staleResult.outcome,"rejected");assert.equal(posts.length,before+1);assert.equal(posts.at(-1).body.expected_balance_minor,10000);
const transferIntent=form({branch_id:branch,expected_balance_minor:8800});fault="after";assert.equal((await call(a.transferReceptionBalance,transferIntent)).outcome,"uncertain");await ok(a.transferReceptionBalance,transferIntent);const recoveredTransfer=await call(a.transferReceptionBalance,transferIntent);assert.ok(recoveredTransfer.notice);assert.equal(await balance(),0);
assert.equal((await call(a.transferReceptionBalance,form({branch_id:branch,review_balance_minor:0}))).outcome,"rejected");
const cash=form({kind:"main_cash",amount:"25.00"}),bank=form({kind:"main_bank",amount:"30.00"});
if(role==="member"){
  assert.equal((await call(a.recordVaultFunding,cash)).outcome,"rejected");
  assert.equal((await call(a.recordMainBankDeposit,form({amount:"1"}))).outcome,"rejected");
  for(const path of ["/vault/treasury","/vault/pending-payments"])await assert.rejects(api(path),e=>e.status===403);
}else{
  await ok(a.recordVaultFunding,cash);await ok(a.recordVaultFunding,bank);
  const deposit=form({amount:"40.00"});fault="after";assert.equal((await call(a.recordMainBankDeposit,deposit)).outcome,"uncertain");
  await ok(a.recordMainBankDeposit,deposit);
  let summary=await api("/vault/treasury");assert.equal(summary.cash_minor,7300);assert.equal(summary.bank_minor,7000);
  const pending=await api("/vault/pending-payments");
  const cashReview=pending.find(p=>p.resolution_eligible&&p.verified_branch_id===branch);
  const history=pending.find(p=>p.electronic_action==="opening_review");
  const retry=pending.find(p=>p.electronic_action==="eligible_retry");
  assert.ok(cashReview&&history&&retry,JSON.stringify(pending));
  const f=form({pending_id:cashReview.pending_id,branch_id:branch,explanation:"Synthetic verified allocation evidence"});
  fault="after";assert.equal((await call(a.resolvePendingVaultPayment,f)).outcome,"uncertain");await ok(a.resolvePendingVaultPayment,f);assert.ok((await call(a.resolvePendingVaultPayment,f)).notice);assert.equal(await balance(),1500);
  const review=form({pending_id:history.pending_id,outcome:"requires_accounting_decision",explanation:"No historical opening evidence"});fault="after";assert.equal((await call(a.reviewElectronicOpeningReceipt,review)).outcome,"uncertain");await ok(a.reviewElectronicOpeningReceipt,review);assert.ok((await call(a.reviewElectronicOpeningReceipt,review)).notice);
  const electronic=form({pending_id:retry.pending_id,explanation:"Synthetic verified electronic receipt"});
  fault="after";assert.equal((await call(a.retryEligibleElectronicReceipt,electronic)).outcome,"uncertain");await ok(a.retryEligibleElectronicReceipt,electronic);assert.ok((await call(a.retryEligibleElectronicReceipt,electronic)).notice);
  summary=await api("/vault/treasury");assert.equal(summary.cash_minor,7300);assert.equal(summary.bank_minor,7800);
  const remaining=await api("/vault/pending-payments");assert.equal(remaining.length,1);assert.equal(remaining[0].review_outcome,"requires_accounting_decision");
}
console.log("VAULT_SERVER_ACTION_REAL_API_PASS",role);
