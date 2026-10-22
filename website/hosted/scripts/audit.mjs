import {readFile,writeFile} from 'node:fs/promises';
import {getLive} from '../worker/live.js';
const stations=JSON.parse(await readFile(new URL('../../../web_data/demo_20261016/stations.json',import.meta.url),'utf8')).stations;
const results=[];
for(const station of stations){const data=await getLive(station);results.push(data);console.log(station.station_id,data.status,data.latest?.end_utc??'none',data.latest?.pm25??'none',data.error_detail??'');}
if(process.argv[2])await writeFile(process.argv[2],JSON.stringify({checked_at_utc:new Date().toISOString(),stations:results},null,2));
