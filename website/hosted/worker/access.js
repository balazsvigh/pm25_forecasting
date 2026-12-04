// Hosted identity is supplied by Sites dispatch; local preview is loopback-only.
export function canWrite(request,env={}){
  if(env.PM25_LOCAL_PREVIEW==='1'&&new URL(request.url).hostname==='127.0.0.1')return true;
  const owner=env.PM25_OWNER_EMAIL?.trim().toLowerCase(),email=request.headers.get('oai-authenticated-user-email')?.trim().toLowerCase();
  if(owner&&email===owner)return true;
  const expected=env.PM25_UPDATE_KEY,provided=request.headers.get('x-pm25-update-key');
  if(!expected||expected.length<32||!provided||provided.length!==expected.length)return false;
  let different=0;for(let i=0;i<expected.length;i++)different|=expected.charCodeAt(i)^provided.charCodeAt(i);
  return different===0;
}
