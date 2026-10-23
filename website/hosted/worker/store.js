// Bounded conditional updates; immutable scientific records use put-once separately.
export async function readJSON(bucket,key){const item=await bucket.get(key);return item?item.json():null;}
export async function updateJSON(bucket,key,transform,{metadata}={}){
  for(let attempt=0;attempt<8;attempt++){
    const previous=await bucket.get(key),old=previous?await previous.json():null;
    const value=transform(old);if(value===null)return old;
    const customMetadata=metadata?metadata(value):undefined;
    const result=await bucket.put(key,JSON.stringify(value),{onlyIf:previous?{etagMatches:previous.etag}:{etagDoesNotMatch:'*'},httpMetadata:{contentType:'application/json'},...(customMetadata?{customMetadata}: {})});
    if(result)return value;
  }throw new Error('Concurrent update conflict; retry');
}
export async function listMetadata(bucket,prefix,{limit=1000}={}){
  const objects=[];let cursor,more=false;
  // R2 may return fewer than limit when metadata is included. Follow pages,
  // retaining a hard object cap and refusing repeated/non-advancing cursors.
  const seen=new Set();
  do{
    const result=await bucket.list({prefix,limit:limit-objects.length,include:['customMetadata'],...(cursor?{cursor}: {})});
    objects.push(...result.objects);more=!!result.truncated;
    if(!more){cursor=null;break;}
    if(!result.cursor||seen.has(result.cursor))throw new Error('Storage listing did not advance');
    cursor=result.cursor;seen.add(cursor);
  }while(objects.length<limit);
  return {objects,truncated:more,cursor:more?cursor:null};
}
