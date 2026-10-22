// Frozen inference only. Tensor order is channel-major, matching PyTorch Conv1d.
export function decodeModel(model){
  const tensors={};
  for(const [k,v] of Object.entries(model.tensors)){
    const bytes=Uint8Array.from(atob(v.data),c=>c.charCodeAt(0));
    tensors[k]={shape:v.shape,values:new Float32Array(bytes.buffer)};
  }
  return {...model,tensors};
}
function conv(x,w,b,dilation=1){
  const [oc,ic,kernel]=w.shape,T=x.length/ic,out=new Float32Array(oc*T);
  for(let o=0;o<oc;o++)for(let t=0;t<T;t++){
    let sum=b.values[o];
    for(let i=0;i<ic;i++)for(let k=0;k<kernel;k++){
      const ti=t-(kernel-1-k)*dilation;
      if(ti>=0)sum+=x[i*T+ti]*w.values[(o*ic+i)*kernel+k];
    }
    out[o*T+t]=sum;
  }
  return out;
}
function normRelu(x,w,b){
  let mean=0;for(const v of x)mean+=v;mean/=x.length;
  let variance=0;for(const v of x)variance+=(v-mean)**2;variance/=x.length;
  const inv=1/Math.sqrt(variance+1e-5),T=x.length/w.values.length;
  for(let i=0;i<x.length;i++)x[i]=Math.max(0,(x[i]-mean)*inv*w.values[Math.floor(i/T)]+b.values[Math.floor(i/T)]);
  return x;
}
function linear(x,w,b){
  const [oc,ic]=w.shape,out=new Float32Array(oc);
  for(let o=0;o<oc;o++){let sum=b.values[o];for(let i=0;i<ic;i++)sum+=w.values[o*ic+i]*x[i];out[o]=Math.max(0,sum);}return out;
}
function sequence(rows){const T=rows.length,C=rows[0].length,a=new Float32Array(T*C);for(let t=0;t<T;t++)for(let c=0;c<C;c++)a[c*T+t]=rows[t][c];return a;}
export function predict(model,input){
  const w=model.tensors;
  const tensor=k=>{if(!w[k])throw new Error('Missing model tensor '+k);return w[k];};
  const stack=(x,name)=>{
    for(let l=0;l<model.config.levels;l++){
      const p=`${name}.net.${l}`,res=w[p+'.skip.weight']?conv(x,tensor(p+'.skip.weight'),tensor(p+'.skip.bias')):x;
      let z=conv(x,tensor(p+'.conv1.conv.weight'),tensor(p+'.conv1.conv.bias'),2**l);
      z=normRelu(z,tensor(p+'.norm1.weight'),tensor(p+'.norm1.bias'));
      z=conv(z,tensor(p+'.conv2.conv.weight'),tensor(p+'.conv2.conv.bias'),2**l);
      z=normRelu(z,tensor(p+'.norm2.weight'),tensor(p+'.norm2.bias'));
      for(let i=0;i<z.length;i++)z[i]=Math.max(0,z[i]+res[i]);x=z;
    }return x;
  };
  if(!Number.isInteger(input.station_idx)||input.station_idx<0||input.station_idx>=tensor('station_emb.weight').shape[0])throw new Error('Unknown trained station embedding');
  const hist=stack(sequence(input.hist.map((r,i)=>[...r,...input.hist_mask[i]])),'hist_tcn');
  const last=Array.from({length:model.config.channels},(_,c)=>hist[c*48+47]);
  const emb=tensor('station_emb.weight').values.subarray(input.station_idx*model.config.station_emb_dim,(input.station_idx+1)*model.config.station_emb_dim);
  const ctx=linear([...last,...emb,...input.cal,...input.static_ctx],tensor('context_proj.0.weight'),tensor('context_proj.0.bias'));
  let future=stack(sequence(input.fc.map((r,i)=>[...r,...input.fc_mask[i],...ctx])),'future_tcn');
  future=conv(future,tensor('head.0.weight'),tensor('head.0.bias'));
  for(let i=0;i<future.length;i++)future[i]=Math.max(0,future[i]);
  const result=conv(future,tensor('head.3.weight'),tensor('head.3.bias'));
  if([...result].some(v=>!Number.isFinite(v)))throw new Error('Non-finite inference result');return [...result];
}
