ARG BASE_IMAGE=ros:jazzy-ros-base
FROM ${BASE_IMAGE}
SHELL ["/bin/bash", "-c"]
WORKDIR /ws
COPY ros2netdoctor src/ros2netdoctor
RUN source /opt/ros/jazzy/setup.bash && colcon build --packages-select ros2netdoctor
ENTRYPOINT ["/ros_entrypoint.sh", "bash", "-c", "source /ws/install/local_setup.bash && exec ros2 netdoctor \"$@\"", "netdoctor"]
