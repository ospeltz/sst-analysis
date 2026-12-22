import os

import numpy as np
import pandas as pd
import plotly.express as px
import streamlit as st
from dotenv import load_dotenv
from haversine import haversine
from supabase import Client, create_client

load_dotenv()
st.set_page_config(page_title="SST passengers", layout="wide")


db_url = "https://nxhgjrdpytpqfjcgkfzb.supabase.co"
db_pub_key = "sb_publishable_yW8UtLFHtIAuins8p7dDjQ_jIrwjKLC"

supabase: Client = create_client(db_url, db_pub_key)
response = supabase.auth.sign_in_with_password(
    {
        "email": os.environ["DB_USER"],
        "password": os.environ["DB_PW"],
    }
)


route_colors = {
    'Sum1': "#121212",
    'Sum2': "#242424",
    'Sum3': "#363636",
    'Sum4': "#484848",
    'Sum5': "#606060",
    'Sum6': "#727272",
    'Blue1':"#005EFF",
    'Blue2':"#0052E1",
    'Blue3':"#0045BD",
    'Blue4':"#003BA2",
    'Blue5':"#00338A",
    'Blue6':"#002B76",
    'Red1':"#FF0000",
    'Red2':"#DE0000",
    'Red3':"#BD0000",
    'Red4':"#890000",
    'Red5':"#6D0000",
    'Red6':"#3E0000",
}
# this stores the data so that when the whole page reruns on changes, it does not
@st.cache_data
def load():
    # TODO this logic will start breaking down if other start logging data

    
    chunk_size, i, data = 1000, 0, []
    while True:
        res = supabase.table("records").select("*").range(i, i+chunk_size).execute()
        i += chunk_size
        data.extend(res.data)
        if len(res.data) < chunk_size:
            break
    
    records = pd.DataFrame(data)
    print(records.shape)

    records.ts = pd.to_datetime(records.ts, format='ISO8601').dt.tz_convert(tz='America/Denver')
    records['date'] = records.ts.dt.date
    records['day_of_week'] = records.ts.dt.day_of_week
    records = pd.concat([records, pd.json_normalize(records.data)], axis=1).sort_values("ts", ascending=True)

    # zero out counts for passive logs
    records.loc[records.passive==True, ['On', 'Off']] = 0

    # calculate distance traveled (in miles) and time elapsed (in seconds) between logs
    records[['dist_traveled', 'delta_t']] = [
        (haversine((r.lat, r.lon), (r1.lat, r1.lon), unit='mi'),
        (r.ts - r1.ts).seconds)
        for (_, r), (_, r1) in zip(
            records.iterrows(),
            records[['lat', 'lon', 'ts']].shift(1).fillna(records.iloc[0]).iterrows()
        )
    ]
    # zero out time on break TODO this is hacky
    records.loc[(records.delta_t > 30*60), 'delta_t'] = 0

    # consolidate logs that likely occured at the same stop
    # havent traveled far or more than 30 minutes has passed
    records['stopseq'] = ((records.dist_traveled > 0.01) | (records.delta_t > 30*60)).cumsum()
    records = records.groupby('stopseq').agg(
        uid=('uid', 'last'),
        ts=('ts', 'last'),
        lat=('lat', 'last'),
        lon=('lon', 'last'),
        acc=('acc', 'last'),
        alt=('alt', 'last'),
        date=('date', 'last'),
        day_of_week=('day_of_week', 'last'),
        On=('On', 'sum'),
        Off=('Off', 'sum'),
        Bus=('Bus', 'last'),
        Route=('Route', 'last'),
        dist_traveled=('dist_traveled', 'sum'),
        delta_t=('delta_t', 'sum'),
        logs_consolidated=('ts', 'count')
    )

    # calculate passengers on board
    records['bus_seq'] = records.Bus.ne(records.Bus.shift(1)).cumsum()
    cumpx = records.groupby('bus_seq')[['On', 'Off']].cumsum()
    records['px_onboard'] = (cumpx.On - cumpx.Off).clip(lower=0) # replaces negatives w 0

    
    pxbyday = records.groupby(['date', 'Route'], as_index=False).sum(numeric_only=True)

    # TODO clean this up, lot of outdated stops, split regional stops into other file
    stops = pd.read_csv('stopsfinal.csv')
    # assign a stop name
    # calculate the distance to every stop, pick the closest one to the recorded point TODO naive
    out = []
    for i, r in records.iterrows():
        stops['dist'] = stops.apply(lambda stopr: haversine((r.lat, r.lon), (stopr['stop_lat'], stopr['stop_lon'])), axis=1)  # noqa: B023
        closest = stops.iloc[np.argmin(stops.dist), :]
        out.append({'stopId': closest.stop_id, 'stopName':closest.stop_name})
    records = pd.concat([records, pd.DataFrame(out)], axis=1)


    return records, pxbyday

# syntax to add a file uploader
# upload = st.sidebar.file_uploader("geologger CSV export", type="csv")
# if upload is None:
#     st.info("Upload a CSV from the app's Export tab to begin.")
#     st.stop()

records, pxbyday = load()

# sidebar filters
# all_forms = list(df["form"].dropna().unique())
# forms = st.sidebar.multiselect("Form", all_forms, default=all_forms)
# max_acc = st.sidebar.slider("Max accuracy (m)", 5, 100, 30)
# view = df[df["form"].isin(forms) & (df["acc"] <= max_acc)]

# c1, c2 = st.columns(2)
# c1.metric("Points shown", len(view))
# c2.metric("Median accuracy (m)", round(view["acc"].median(), 1))

# fig = px.scatter_map(view, lat="lat", lon="lon", color="form",
#                      hover_data=view.columns.tolist(), zoom=12, height=600,
#                      map_style="open-street-map", center={'lat': 40.48467627659952, 'lon':-106.83182377110518})
# st.plotly_chart(fig, width='stretch')

# st.dataframe(view)

# passengers by date and route
# TODO add in dates i didnt work for continuous x axis
fig = px.bar(pxbyday, x='date', y='On', color='Route', 
             title='Passengers Carried by Date', 
             color_discrete_map=route_colors
             )

# total passengers carried
totalpx = pxbyday.On.sum()

# total time driving
bustime = records.groupby('bus_seq').agg(starttime=('ts', 'min'), stoptime=('ts', 'max'))
totaltime = (bustime.stoptime - bustime.starttime).dt.seconds.sum()

# total miles traveled TODO this will be more accurate when i get a passsive log
totaldist = records.dist_traveled.sum()

# passenger miles and hours
records['px_hours'] = records.px_onboard * records.delta_t.shift(1)
records['px_miles'] = records.px_onboard * records.dist_traveled.shift(1)

st.badge(f"Total Passengers Carried: {int(totalpx)} since {pxbyday.date.min()}")
st.badge(f"Miles Driven: {totaldist:.1f} mi")
st.badge(f"Time Driven: {totaltime // (60 * 60 * 24)} days {totaltime % (60 * 60 * 24) / (60 * 60):.1f} hours")
st.badge(f"Passenger Miles: {records.px_miles.sum():.1f}, Avg: {records.px_miles.sum()/totaldist:.1f}")
# st.badge(f"Passenger Hours: {records.px_hours.sum()/}, Avg: {records.px_miles.sum()/totaltime}")

st.plotly_chart(fig, width='stretch')

# stops = pd.read_csv('data/steamboatsprings-co-us/stops.txt')
# map = px.scatter_map(stops, "stop_lat", "stop_lon", hover_name="stop_name")

# st.plotly_chart(map)

records['hour'] = records.ts.dt.hour
stoputil = records.groupby(["stopName", "hour"], as_index=False).agg(
    stops=pd.NamedAgg("stopName", "count"), 
    pxon=pd.NamedAgg("On", "sum"), 
    pxoff=pd.NamedAgg("Off", "sum"),
)
# get every combo of stopName and hour
timestop = pd.MultiIndex.from_product(
    [records.stopName.unique(), range(24)], 
    names=['stopName', 'hour']
).to_frame(index=False)
stoputil = stoputil.merge(timestop, how='outer', on=['stopName', 'hour'])
stoputil.pxoff = stoputil.pxoff * -1

selection = st.selectbox("Select Stop:", options=stoputil.stopName.unique())
subdf = stoputil[stoputil.stopName==selection]
fig = px.bar(subdf, x="hour", y=["pxon", "pxoff"])
st.plotly_chart(fig)
