#!/usr/bin/env bash
# Installs what Flux needs to run, and Flux itself, from the same files Flux reads
# afterwards. Run it once on a new cluster. From then on, Flux applies changes from git.
set -euo pipefail
cd "$(dirname "$0")/apps"

install() {
  local namespace=$1 name=$2
  local release=$namespace/$name/app/helmrelease.yaml

  yq '.spec.values // {}' "$release" | helm upgrade --install "$name" \
    "$(yq .spec.chart.spec.url "$release")" \
    --version "$(yq .spec.chart.spec.ref.tag "$release")" \
    --namespace "$namespace" --create-namespace \
    --values - --wait
}

# Cilium looks for these only when it starts.
kubectl apply --server-side --kustomize network/gateway-api-crds/app

install kube-system cilium
install kube-system coredns
install flux-system flux-operator
install flux-system flux-instance
