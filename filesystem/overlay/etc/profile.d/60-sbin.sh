# Diagnostic tools such as ifconfig, ethtool and hwclock are in sbin.
# Let every user run them. Changing settings still needs sudo.
case ":$PATH:" in
*:/usr/sbin:*) ;;
*) PATH="$PATH:/usr/local/sbin:/usr/sbin:/sbin"; export PATH ;;
esac
