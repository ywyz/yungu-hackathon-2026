const fs = require("node:fs");
const {createRequire}=require("node:module");
const path=require("node:path");
const root=path.resolve(__dirname,"../../youjian-mingtian/frontend");
const local=createRequire(path.join(root,"package.json"));
const ts=local("typescript"),vue=local("vue");
const log={};

function component(file, extra, get) {
    let src=fs.readFileSync(path.join(root,"src/classroom",file),"utf8");
    if (file.endsWith(".vue")) src=src.split('<script setup lang="ts">')[1].split("</script>")[0];
    const compiled=ts.transpileModule(src+"\n"+extra,{compilerOptions:{
        module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022
    }}).outputText;
    const imports={
        vue:{...vue, onMounted:()=>{}, watch:()=>{}},
        "../api/client":{get},
        "element-plus":{ElMessage:{error:()=>{}}}
    };
    const result={};
    new Function("require","exports",compiled)(module=>imports[module]??{},result);
    return result;
}

async function check() {
    let release;
    const sick=component("views/SicknessView.vue","export {rows,range,load}",
        ()=>new Promise(resolve=>{release=resolve}));
    sick.rows.value=[{date:"2026-09-23"}];
    sick.range.value=["2026-09-25","2026-09-25"];
    const pending=sick.load();
    log.U2={while_pending:sick.rows.value.map(r=>r.date)};
    sick.range.value=null;
    await sick.load();
    release({rows:[{date:"2026-09-25"}],stats:{children:1}});
    await pending;
    log.U2.range=sick.range.value;
    log.U2.after_clear_and_reply=sick.rows.value.map(r=>r.date);

    const replies=[];
    let calendarFails=false;
    const settings=component("views/SettingsView.vue",
        "export {month,loadConfig,configForm,canSave}",url=>{
            if (url.includes("/calendar?")) {
                if (calendarFails) return Promise.reject(Error("calendar unavailable"));
                return Promise.resolve({days:[]});
            }
            return new Promise(resolve=>replies.push(resolve));
        });
    const cfg=(month,fee)=>({month,workdays:19,meal_rate_cents:fee,
        care_base_cents:57200,afterschool_fee_cents:10000,care_tiers:[]});
    const load=month=>{
        settings.month.value=month;
        return settings.loadConfig();
    };
    const first=load("2026-09"), second=load("2026-10"), last=load("2026-09");
    replies[2](cfg("2026-09",1100));
    await last;
    log.U1={latest_fee:settings.configForm.value.mealYuan};
    replies[1](cfg("2026-10",1200));
    await second;
    replies[0](cfg("2026-09",1000));
    await first;
    log.U1.after_late_first_september=settings.configForm.value.mealYuan;
    calendarFails=true;
    const failure=load("2026-09");
    replies[3](cfg("2026-09",1100));
    await failure;
    log.U1.save_allowed_on_calendar_error=settings.canSave.value;

    global.window={localStorage:{getItem(){throw Error("storage unavailable")}}};
    global.fetch=async (url,init)=>{
        log.D1={url,has_visitor_header:Boolean(init.headers["X-YJM-Visitor"])};
        return {ok:true,json:async()=>({})};
    };
    await component("api/client.ts","").post("/demo/reset");
    console.log(JSON.stringify(log,null,2));
}
check().catch(error=>{console.error(error);process.exitCode=1});
