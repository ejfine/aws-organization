import random
from uuid import uuid4

from lab_auto_pulumi import WorkloadLifecycle

from aws_organization.lib import resolve_account_lifecycles


class TestResolveAccountLifecycles:
    def test_When_one_account_has_an_override__Then_it_gets_the_override_and_the_other_gets_the_workload_lifecycle(
        self,
    ):
        overridden_suffix = str(uuid4())
        other_suffix = str(uuid4())
        workload_lifecycle, override = random.sample(list(WorkloadLifecycle), k=2)

        actual = resolve_account_lifecycles(
            account_name_suffixes=[overridden_suffix, other_suffix],
            workload_lifecycle=workload_lifecycle,
            overrides={overridden_suffix: override},
        )

        assert actual == {overridden_suffix: override, other_suffix: workload_lifecycle}
