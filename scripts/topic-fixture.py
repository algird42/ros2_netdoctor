"""Isolated ROS graph for docker-topic-test.bash."""
import rclpy
from rclpy.qos import qos_profile_sensor_data
from geometry_msgs.msg import PointStamped
from std_msgs.msg import String

rclpy.init()
node = rclpy.create_node('fixture')
clock = node.create_publisher(PointStamped, '/ticks', 10)
node.create_subscription(PointStamped, '/ticks', lambda msg: None, 10)
bad = node.create_publisher(String, '/bad', qos_profile_sensor_data)
node.create_subscription(String, '/bad', lambda msg: None, 10)
node.create_publisher(String, '/silent', 10)


def publish():
    msg = PointStamped()
    msg.header.stamp = node.get_clock().now().to_msg()
    clock.publish(msg)
    bad.publish(String(data='private-sample'))


node.create_timer(0.1, publish)
try:
    rclpy.spin(node)
except (KeyboardInterrupt, rclpy.executors.ExternalShutdownException):
    pass
finally:
    node.destroy_node()
    rclpy.try_shutdown()
