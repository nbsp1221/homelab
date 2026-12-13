baseline_packages = ["jq", "tmux"]
swap_size_mb = 4096
zswap_enabled = True

egress_shaping = [
    {"after_tb": 0, "rate_mbit": None},
    {"after_tb": 3, "rate_mbit": 300},
    {"after_tb": 5, "rate_mbit": 100},
    {"after_tb": 8, "rate_mbit": 20},
    {"after_tb": 9, "rate_mbit": 2},
]
