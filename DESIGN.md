### Assumptions Made
- I have created a patient history object to store information like threshold, as it might be a security risk to have that kind of sensitive data stored on a device, instead it is much safer to have it in the server side.
- All timestamp are in UTC as because of changing timezones and wanted the 24 hrs calculation to be accurate as possible.
- Assumed duplicate reading should not be punished and instead of raising 400, I just ignored the duplicates

### Data Model
I used a light weighted json file named "cgm_data.json" to store data. It is protected by asyncio,lock to have mantain thread safety
#### The structure of JSON file:
- current_state: Dictionary to map patient id to list of reading history which is important for getting readings within 24 hours and its calculations.
- patient_history: Dictionary storing patient specific information like custom thresholds. If there are no threshold specified a default value will be used in that case.
- alerts: a list of alert objects that contain signal warnings. Implemented alerts for glucose thresholds and device battery levels.

### Alert Mechanism
- Alerts will be generated only if battery is below the critical level and/or glucose level is out of the threshold range.
- Before generating a alert it will be checked if the same alert already exists and it is OPEN, so i would not be enetered into the list and be silently supressed
- At this point the system hasn't have a mechanism to resolve an update and will remian open.
- Right now check for alerts happens during the http request. But at a higher scale the ingest end point would only put data in a queue like kafka where then it will be evaluated and resolved by a worker in the background and then send a notification.

### Trade-offs
- Sorting when reading and Sorting when saving: To handle problem of delayed or out-of-order readings, I choose to ingest the reading as soon as they come in and sort them only when user request for a summary. This made process of saving data fast, which is important for systems that are getting data frequently, but this process will make the summary creation process a bit slow as it requires to sort data first.

- JSON file or a database: I preferred to use json file with asyncio locks for protection in this task. As it was easy to set up, but the downside of this only one data entry could be written at one time, which slows the process down if multiple enteries came together.

### Improvements that could be made:
- Use a Time Series Database instead of a JSON file with a global asyncio lock which only lets the program to ingest code one at a time. Using a time series database like InfluxDB would allow concurrent additions and would let calculations like last 24 hours percentage to be far more easier as it could be done by queries, rathar than loading arrays in the memory.

- Background processing using queues: rightnow evaluate() function is being called during /ingest. I would like to change that as it make ingestion slower than it is supposed to be. Instead of this ingest function to pass the data to a queue and give a response. Later a background function should fetch the data from queue and evaluate the data for alert and send notifications.

- Alert resolve mechanism: Currently, there is no option to resolve an alert, so for that I would like introduce a functionality to mark an alert as RESOLVED from OPEN when a doctor/ medical worker resolved it and mark it or if the future n readings are normal for the same patient it should automatically mark the alert as resolved.

- Alert Timestamps: At this point we are taking the server's current time to record an alert (opened_at) but it will be better to use recorded_at time so it the program can deal with out of order delay, and it could accurately show when the event actually occured, not when server processed it.

- Deletion of Data: Rightnow the current_state array would be growing infinitely. To handle this I could introduce a function that will delete data from the array if it is N days old. This will free up memory and make the summary creation process quicker.
