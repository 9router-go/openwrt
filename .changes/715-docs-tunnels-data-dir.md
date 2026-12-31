### docs(OPENWRT): name the Tunnels cloudflared location $data_dir/bin (#715)

- the Tunnels section stated the cloudflared download location as the hardcoded default /opt/9router/bin/ while the launcher, postinst and prerm all resolve $data_dir/bin; the sentence now names the data directory's bin/ with the default spelled once, and "Keep /opt writable" follows the data_dir the box actually uses.