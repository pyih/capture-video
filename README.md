# install systemd services

`mkdir -p /opt/capture`
`cp capture_video.py /opt/capture/capture_video.py`
`cp Nord.json East.json South.json Street.json /opt/capture/`
`cp capture-video@.service /etc/systemd/system/capture-video@.service`
`systemctl daemon-reload`
`systemctl enable --now capture-video@Nord`
`systemctl enable --now capture-video@East`
`systemctl enable --now capture-video@South`
`systemctl enable --now capture-video@Street`
