import {defineConfig} from "@playwright/test"
export default defineConfig({testDir:"./e2e",workers:1,use:{baseURL:"http://127.0.0.1:5173",trace:"off"},webServer:[
  {command:"python -m uvicorn portal.api:create_app --factory --port 8000",cwd:"../backend",env:{PORTAL_MODE:"mock",MOCK_DB:"/tmp/relay-e2e-"+process.pid+".sqlite"},url:"http://127.0.0.1:8000/health",reuseExistingServer:false},
  {command:"npm run dev -- --strictPort",url:"http://127.0.0.1:5173",reuseExistingServer:false}]})
