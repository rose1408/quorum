// GitHub Actions entry point for the economic calendar collector. The logic lives in ../news-core.mjs so the Worker can share it.
import {d1Client,flushUsage} from "./deriv-collector.mjs";
import {run} from "../news-core.mjs";
export * from "../news-core.mjs";

if(import.meta.url===`file://${process.argv[1]}`){
  const {CF_ACCOUNT_ID,CF_D1_DATABASE_ID,CF_API_TOKEN}=process.env;
  if(!CF_ACCOUNT_ID||!CF_D1_DATABASE_ID||!CF_API_TOKEN){console.error("Missing CF_ACCOUNT_ID, CF_D1_DATABASE_ID or CF_API_TOKEN");process.exit(2);}
  const query=d1Client({accountId:CF_ACCOUNT_ID,databaseId:CF_D1_DATABASE_ID,token:CF_API_TOKEN});
  const result=await run({query});
  await flushUsage(query,"github-news");
  console.log(JSON.stringify(result));
  process.exit(result.ok?0:1);
}
