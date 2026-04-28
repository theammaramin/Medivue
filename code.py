import json
import os
import asyncio
from datetime import datetime, timedelta, timezone
from fastapi import FastAPI, HTTPException, Request, Depends, Query
from pydantic import BaseModel, Field, validator
from typing import List, Optional, Dict

app = FastAPI()

#data models for request payloads
class ReadingPayload(BaseModel):
    glucose_mgdl: float = Field(..., gt=0, lt=1000)
    battery_pct: int= Field(...,lt=0,gt=100)
    signal_quality: str
    recorded_at: datetime
  
  #check if it is a correct signal  
    @validator('signal_quality')
    def sigValidate(cls, v):
        if v not in ["good", "poor", "degraded"]:
            raise ValueError("invalid signal")
        return v

#data model for device payload
class DevicePayload(BaseModel):
    device_id: str
    patient_id: str
    reading: ReadingPayload

# database preparation
dbFile= "cgm_data.json"
dbLock= asyncio.Lock() #thread safe lock for db access

#function to initialize the db file if it does not exist
def initDb():
    if not os.path.exists(dbFile):
        #data format for the db file
        iniData= {
            "current_state": {}, #{"patient_id":, "reading":{...}}}
            "patient_history": {}, #{"patient_id": {upper bound, lower bound}
            "alerts": []
        }
        with open(dbFile,'w') as f:
            json.dump(iniData,f,indent=2)
        
initDb()

#function to read
async def readDb():
    async with dbLock:
        with open(dbFile,'r') as f:
           return json.load(f)

#function to write to db
async def writeDb(data):
    async with dbLock:
        with open(dbFile,'w') as f:
            json.dump(data,f,indent=2)


#ingestion endpoint (Task 1)

@app.post("/ingest")
async def ingestReading(payload: DevicePayload):
    #check timestamp is not in the future
    current= datetime.now(timezone.utc)
    if payload.reading.recorded_at > current:  
        raise HTTPException(status_code=400, detail="timestamp in the future")
    
    dbData=await readDb()

#assume patient history is not implemented yet, we will just store the current reading and evaluate it for alerts
    patientId= payload.patient_id
    deviceId= payload.device_id
    recodedAt= payload.reading.recorded_at.isoformat()
    
    #if patient is new
    if patientId not in dbData["current_state"]:
        dbData["current_state"][patientId]=[]
    
    #check for duplicate reading
    for r in dbData["current_state"][patientId]:
        #if same device and timestamp already exists, it will be a duplicate
        if r["device_id"] == deviceId and r["reading"]["recorded_at"] == recodedAt: 
            return{"status": "sucess", "message": "duplicate ignored"}



    #append new reading
    newReading= {
        "device_id": deviceId,
        "patient_id": patientId,
        "reading":{
            "glucose_mgdl": payload.reading.glucose_mgdl,
            "battery_pct": payload.reading.battery_pct,
            "signal_quality": payload.reading.signal_quality,
            "recorded_at": recodedAt
        }
    }

    dbData["current_state"][patientId].append(newReading) #store the reading in current state


    #task 2 to evaluate
    evaluate(dbData,payload)
    await writeDb(dbData)

    return{"status": "sucess", "message": "evaluation done and reading stored"}

#function to evaluate the reading and generate alerts if needed
def evaluate(dbData:dict, payload: DevicePayload):
    glucose= payload.reading.glucose_mgdl

    #fetch patient history from db, if not available use default thresholds
    patientHistory= dbData.get("patient_history", {}).get(payload.patient_id, {"lower_bound": 70.0, "upper_bound": 180.0})

    alerts = [] #list to store alerts

    if glucose< patientHistory["lower_bound"]: #lower bound check
        alerts.append("LOW_GLUCOSE")
    elif glucose > patientHistory["upper_bound"]: #upper bound check
        alerts.append("HIGH_GLUCOSE")

    if payload.reading.battery_pct<10: #battery percentage less than 10%
        alerts.append("CRITICAL_BATTERY")
    
    #check for existing active alerts of the same type
    for alertType in alerts:
        activeAlert = None

        for a in dbData["alerts"]:
            #if active alert of the same type for the patient, do not create a new alert
            if(a["patient_id"] == payload.patient_id and a["alert_type"] == alertType and a["status"] == "OPEN"): 
                activeAlert = a
                break

        if not activeAlert:
            #create a new alert
            dbData["alerts"].append({
                "patient_id": payload.patient_id,
                "device_id": payload.device_id,
                "alert_type": alertType,
                "status": "OPEN",
                "opened_at": datetime.now(timezone.utc).isoformat()
            })


#Task 3 patient summary
@app.get("/patients/{patient_id}/summary")
async def getPatient(patient_id:str, N: int = Query(12)):
    dbData= await readDb() #read the db data to get patient history and alerts

    #get patient history
    patientHistory= dbData.get("current_state", {}).get(patient_id,[]) 

    if not patientHistory:
        raise HTTPException(status_code=404, detail="data not found")
    
    patientHistory.sort(key=lambda x: x["reading"]["recorded_at"]) #sort the history by recorded_at timestamp to get the latest readings

    #get alerts for the patient
    activeAlerts=[]

    for a in dbData.get("alerts", []):
        #check for active alerts for the patient and add them to the activeAlerts list
        if a["patient_id"] == patient_id and a["status"] == "OPEN":
            activeAlerts.append({
                "alert_type": a["alert_type"],
                "opened_at": a["opened_at"]
            })

    now= datetime.now(timezone.utc)
    twentyFourHoursAgo = now - timedelta(hours=24) #time 24 hours ago
    
    #consider only readings from the last 24 hours
    config= dbData.get("patient_history", {}).get(patient_id, {"lower_bound": 70.0, "upper_bound": 180.0}) 

    last24Hrs=[] #list to store readings from the last 24 hours for time in range calculation
    for r in patientHistory:
        recordedAt= datetime.fromisoformat(r["reading"]["recorded_at"])
        recordedAt= recordedAt.replace(tzinfo=timezone.utc) #ensure recordedAt is timezone aware for accurate comparison
        if recordedAt >= twentyFourHoursAgo: #check within 24 hours
            last24Hrs.append(r)
    
    count=0
    for r in last24Hrs:
        glucose= r["reading"]["glucose_mgdl"] #check if glucose is within the range 

        if (glucose > config["lower_bound"] and glucose < config["upper_bound"]):
            count+=1
    
    if len(last24Hrs)>0:
        percentage= (count/len(last24Hrs))*100 #percentage of readings in range
    else:
        percentage=0.0  
    
    #get latest battery and signal status across devices
    deviceHealth={}
    for r in patientHistory:
        deviceHealth[r["device_id"]]={
            "battery_pct": r["reading"]["battery_pct"],
            "signal_quality": r["reading"]["signal_quality"]
        }
    
    return {
        "patient_id": patient_id,
        "last_reading": patientHistory[-N:],
        "time_in_range_percentage": percentage,
        "active_alerts": activeAlerts,
        "device_health": deviceHealth,
    }