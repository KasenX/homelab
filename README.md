# Homelab

A single Raspberry Pi 5 running [k3s](https://k3s.io). Its OS settings and the k3s
install are kept in this repo and applied with Ansible from a laptop.

The previous setup (systemd VictoriaMetrics and Grafana, Shelly scripts) is in git
history: see the "Snapshot systemd-based monitoring stack" commit.

## 1. Prepare the Pi

Reserve `192.168.0.2` for the Pi's MAC address in the router's DHCP settings.

Flash **Raspberry Pi OS Lite (64-bit)** with Raspberry Pi Imager. In its settings,
set the hostname to `pi`, the user to `jakub`, add your SSH key and turn on SSH.

> Reflashing wipes everything on the card. Back up first.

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
- turns on the memory cgroup, which k3s needs, and reboots the Pi if it was off;
- installs k3s with its default settings.

A second run should report `changed=0`. Then check the node:

```sh
ssh -t jakub@192.168.0.2 sudo k3s kubectl get nodes
```

To upgrade k3s, change `k3s_version` in `roles/k3s/defaults/main.yml` and run the
playbook again. Don't skip minor versions.

## Layout

```
ansible/
  site.yml              what runs where
  inventory.yml         the machines and how to reach them
  group_vars/all.yml    settings shared by all machines
  roles/base/           OS settings
  roles/k3s/            k3s
  requirements.txt      Ansible itself
  requirements.yml      Ansible collections
```
