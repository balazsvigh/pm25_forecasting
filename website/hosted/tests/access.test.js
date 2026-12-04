import test from 'node:test';import assert from 'node:assert/strict';
import {canWrite} from '../worker/access.js';
const request=headers=>new Request('https://example.test/api/jobs',{headers});
test('Public writes fail closed; authenticated visitors need the configured owner identity',()=>{
 assert.equal(canWrite(request({})),false);assert.equal(canWrite(request({'oai-authenticated-user-email':'other@example.test'}),{PM25_OWNER_EMAIL:'owner@example.test'}),false);
 assert.equal(canWrite(request({'oai-authenticated-user-email':'Owner@Example.Test'}),{PM25_OWNER_EMAIL:'owner@example.test'}),true);
});
test('Updaters need the full configured secret; service access alone does not grant writes',()=>{
 const env={PM25_UPDATE_KEY:'x'.repeat(43)};assert.equal(canWrite(request({'OAI-Sites-Authorization':'Bearer arbitrary'}),env),false);
 assert.equal(canWrite(request({'x-pm25-update-key':'x'.repeat(42)}),env),false);assert.equal(canWrite(request({'x-pm25-update-key':'x'.repeat(43)}),env),true);
 assert.equal(canWrite(request({'x-pm25-update-key':'short'}),{PM25_UPDATE_KEY:'short'}),false);
});
test('Local preview writes require explicit local configuration and a loopback URL',()=>{
 assert.equal(canWrite(new Request('http://127.0.0.1:8765/api/jobs'),{PM25_LOCAL_PREVIEW:'1'}),true);
 assert.equal(canWrite(request({}),{PM25_LOCAL_PREVIEW:'1'}),false);
});
