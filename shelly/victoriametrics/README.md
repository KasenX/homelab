Import `grafana-dashboard.json` using **Dashboards → New → Import** in Grafana.
Select your VictoriaMetrics **Prometheus** data source when prompted, then
click **Import**. The dashboard uses Grafana's classic dashboard JSON format
and built-in Stat and Time series panels.

If you need to create the data source, choose **Prometheus** and set its server
URL to `http://192.168.0.188:8428`, then use **Save & test**. The URL must be
reachable from the Grafana server. Set the scrape interval setting to `5s`
to match these scripts' reporting interval; Grafana uses this setting for
queries, and it does not configure a scraper.

The dashboard refreshes every 5 seconds and initially shows the last 6 hours.
The Plug selector filters `main` and `workstation`; the Location selector
filters `indoor` and `balcony` independently.

Included panels:

- Current power, relay state, reading age, and samples per minute for each plug.
- Power, voltage, current, and relay history.
- Current temperature, humidity, battery percentage, and temperature reading age.
- Temperature and humidity history for both locations.

Electrical panels stop carrying readings forward after 30 seconds without a
sample. Climate panels carry the last known reading forward for up to 30
minutes, since BLU sensors report less often. The age panels show the time
since the actual sample timestamp and search back 24 hours. Missing readings
are not replaced with zero. Climate age thresholds are 15 and 30 minutes;
adjust them and the 30-minute query windows if your sensors report less often.

Expected metrics are `shelly_power`, `shelly_voltage`, `shelly_current`, and
`shelly_relay` with a `host` label, plus `shelly_climate_temperature`,
`shelly_climate_humidity`, and `shelly_climate_battery` with a `location` label.
This assumes VictoriaMetrics' default Influx measurement/field naming.

The JSON was checked locally for valid structure, panel layout, data-source
references, and metric names. It has not been imported into your live Grafana.

References: [Grafana dashboard import](https://grafana.com/docs/grafana/latest/visualizations/dashboards/build-dashboards/import-dashboards/),
[VictoriaMetrics with Grafana](https://docs.victoriametrics.com/victoriametrics/integrations/grafana/).
