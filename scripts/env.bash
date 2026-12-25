# Source this file from Bash. Keep ROS on Ubuntu's Python even with Conda active.
_netdoctor_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ ! -f /opt/ros/jazzy/setup.bash ]]; then
    echo 'ROS 2 Jazzy is required in /opt/ros/jazzy.' >&2
    return 1
fi
unset PYTHONHOME
export PATH="/usr/bin:/bin:$PATH"
source /opt/ros/jazzy/setup.bash || return 1
if [[ -f "$_netdoctor_root/install/local_setup.bash" ]]; then
    source "$_netdoctor_root/install/local_setup.bash" || return 1
fi
unset _netdoctor_root
