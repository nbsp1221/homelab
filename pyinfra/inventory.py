home = ["retn0-srv-main", "retn0-srv-mini-01"]

gcp = ["retn0-srv-gcp-01"]
oci = [("retn0-srv-oci-main", {"egress_rate_mbit": 30})]
cloud = [*gcp, *oci]
