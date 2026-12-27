# Homelab

A single Raspberry Pi 5 running Kubernetes, with all of its configuration in this repo:

- Ansible, run from a laptop, sets up the OS and [k3s](https://k3s.io).
- [Flux](https://fluxcd.io) keeps everything inside Kubernetes in line with `kubernetes/`
  on the `master` branch. k3s's bundled add-ons are all turned off.

The previous setup (systemd VictoriaMetrics and Grafana, Shelly scripts) is in git
history: see the "Snapshot systemd-based monitoring stack" commit.

## 1. Prepare the Pi

Reserve `192.168.0.2` for the Pi's MAC address in the router's DHCP settings.

Flash **Ubuntu Server 26.04 LTS (64-bit)** with Raspberry Pi Imager. In its settings,
set the hostname to `pi`, the user to `jakub`, add your SSH key and turn on SSH.

Raspberry Pi OS won't do: its kernel is built without BTF, which
[Cilium requires](https://docs.cilium.io/en/stable/operations/system_requirements/).

> Reflashing wipes everything on the card. Back up first.

The first boot can end without an IPv4 address. If the Pi doesn't show up on the network
within a few minutes, turn it off and on again.

Then log in once to accept the new SSH host key. If an earlier system used this
address, forget its key first:

```sh
ssh-keygen -R 192.168.0.2
ssh jakub@192.168.0.2
```

## 2. Apply the OS settings and install k3s

```sh
python3 -m venv .venv && .venv/bin/pip install -r ansible/requirements.txt
cd ansible
../.venv/bin/ansible-galaxy collection install -r requirements.yml
../.venv/bin/ansible-playbook site.yml -K --check --diff   # preview
../.venv/bin/ansible-playbook site.yml -K --diff
```

`-K` asks for the sudo password. The playbook:

- sets the hostname (the machine's name in `inventory.yml`) and timezone, and turns on
  unattended security upgrades;
- installs k3s with the settings in `roles/k3s/files/config.yaml`.

A second run should report `changed=0`. The node stays `NotReady` until Cilium is
installed in step 4.

To upgrade k3s, change `k3s_version` in `roles/k3s/defaults/main.yml` and run the
playbook again. Don't skip minor versions, and check that Cilium supports the new one.

## 3. Connect kubectl

The admin kubeconfig is readable only by root on the Pi. Copy it over:

```sh
ssh -t jakub@192.168.0.2 sudo install -m 600 -o jakub /etc/rancher/k3s/k3s.yaml k3s.yaml
scp jakub@192.168.0.2:k3s.yaml ~/.kube/homelab.conf && ssh jakub@192.168.0.2 rm k3s.yaml
sed -i '' -e 's/127.0.0.1/192.168.0.2/' -e 's/: default$/: homelab/' ~/.kube/homelab.conf
export KUBECONFIG=~/.kube/homelab.conf
```

## 4. Hand the cluster over to Flux

Flux needs a network and DNS to run, so `bootstrap.sh` installs Cilium, CoreDNS and then
Flux, all from the same files Flux reads afterwards. It needs `helm` and `yq`.

Flux reads GitHub, not your laptop, so push first. It also needs the private key that
decrypts the secrets in this repo, which is kept in the password manager.

```sh
kubectl create namespace flux-system
kubectl -n flux-system create secret generic sops-age --from-file=age.agekey=homelab.agekey
kubernetes/bootstrap.sh
flux get kustomizations
```

From then on, change the cluster by pushing to `master`. Flux checks for new commits
every minute.

## Add an app

```
kubernetes/apps/<namespace>/
  kustomization.yaml    lists the namespace's apps
  namespace.yaml
  <app>/
    ks.yaml             how Flux deploys it: path, what it depends on
    app/                what gets deployed
      kustomization.yaml
      helmrelease.yaml
```

Pin exact chart versions, so that every upgrade is a commit.

## Names and certificates

Apps are at `https://<app>.home.jakubjanecek.dev`, reachable only from the home network.
In Cloudflare, `*.home` is an A record pointing to `192.168.0.2` ("DNS only"). To publish
an app, add an HTTPRoute to the `home` Gateway in the `network` namespace, like Grafana's.

Cilium serves the Gateway. cert-manager gets its wildcard certificate from Let's Encrypt,
proving ownership of the domain through the Cloudflare API.

## Secrets

The repo is public, so secrets are encrypted with [SOPS](https://getsops.io) and an age
key. Name the file `*.sops.yaml`, add `spec.decryption` to the app's `ks.yaml` (see
Grafana's), and edit it with:

```sh
sops edit kubernetes/apps/monitoring/grafana/app/secret.sops.yaml
```

## Backups

VictoriaMetrics is the only app whose data isn't in this repo. A CronJob backs it up to S3
every night: `daily-1` to `daily-7` hold the last week, `monthly-01` to `monthly-12` the
last year. Run it right away with:

```sh
kubectl -n monitoring create job --from=cronjob/victoria-metrics-backup backup-now
```

Restore with [vmrestore](https://docs.victoriametrics.com/victoriametrics/vmrestore/) while
VictoriaMetrics is stopped.

## Shelly plugs

Each plug runs a script that sends its readings to VictoriaMetrics every 5 seconds. After
changing one, upload it:

```sh
shelly/upload.sh shelly/main.js 192.168.0.210
shelly/upload.sh shelly/workstation.js 192.168.0.211   # the fridge
```

## Layout

```
ansible/
  site.yml              what runs where
  inventory.yml         the machines and how to reach them
  group_vars/all.yml    settings shared by all machines
  roles/base/           OS settings
  roles/k3s/            k3s without its bundled add-ons
  requirements.txt      Ansible itself
  requirements.yml      Ansible collections
kubernetes/
  bootstrap.sh          first install of Cilium, CoreDNS and Flux
  apps/                 everything in the cluster, by namespace
shelly/                 scripts running on the Shelly plugs
```
