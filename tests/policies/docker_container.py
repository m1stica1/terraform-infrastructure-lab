"""Check Docker resources before Terraform contacts a daemon."""
from ipaddress import ip_address

from checkov.common.models.enums import CheckCategories, CheckResult
from checkov.terraform.checks.resource.base_resource_check import BaseResourceCheck


class DisabledFlag(BaseResourceCheck):
    def __init__(self, check_id, flag):
        self.flag = flag
        super().__init__(name=f"Keep {flag} disabled on Docker containers",
                         id=check_id, categories=[CheckCategories.GENERAL_SECURITY],
                         supported_resources=["docker_container"])

    def scan_resource_conf(self, conf):
        # Both Docker flags default to false. Reject unresolved expressions.
        if conf.get(self.flag, [False]) == [False]:
            return CheckResult.PASSED
        return CheckResult.FAILED


class LoopbackPorts(BaseResourceCheck):
    def scan_resource_conf(self, conf):
        for port in conf.get("ports", []):
            try:
                address = ip_address(port["ip"][0])
            except (KeyError, IndexError, TypeError, ValueError):
                return CheckResult.FAILED
            if not address.is_loopback:
                return CheckResult.FAILED
        return CheckResult.PASSED


privileged = DisabledFlag("CKV_TIL_1", "privileged")
publish_all = DisabledFlag("CKV_TIL_2", "publish_all_ports")
loopback = LoopbackPorts(name="Bind every published port to an explicit loopback address",
                         id="CKV_TIL_3", categories=[CheckCategories.NETWORKING],
                         supported_resources=["docker_container"])
