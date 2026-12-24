import random
from uuid import uuid4

import pytest
from lab_auto_pulumi import WorkloadLifecycle

from aws_organization.lib import UnknownAccountSuffixError
from aws_organization.lib import resolve_account_lifecycles
from aws_organization.lib import workload_info_is_protected


class TestResolveAccountLifecycles:
    def test_When_one_account_has_its_own_lifecycle__Then_only_the_other_gets_the_workload_lifecycle(self):
        suffix_with_own_lifecycle = str(uuid4())
        other_suffix = str(uuid4())
        workload_lifecycle, own_lifecycle = random.sample(list(WorkloadLifecycle), k=2)

        actual = resolve_account_lifecycles(
            account_name_suffixes=[suffix_with_own_lifecycle, other_suffix],
            workload_lifecycle=workload_lifecycle,
            account_lifecycles={suffix_with_own_lifecycle: own_lifecycle},
        )

        assert actual == {suffix_with_own_lifecycle: own_lifecycle, other_suffix: workload_lifecycle}

    def test_When_lifecycle_given_for_an_account_that_does_not_exist__Then_error_names_it_and_the_known_account(
        self,
    ):
        unknown_suffix = str(uuid4())
        known_suffix = str(uuid4())

        with pytest.raises(UnknownAccountSuffixError, match=rf"{unknown_suffix}.*{known_suffix}"):
            _ = resolve_account_lifecycles(
                account_name_suffixes=[known_suffix],
                workload_lifecycle=random.choice(list(WorkloadLifecycle)),
                account_lifecycles={unknown_suffix: random.choice(list(WorkloadLifecycle))},
            )


class TestWorkloadInfoIsProtected:
    def test_When_only_one_account_may_not_be_closed_yet__Then_protected(self):
        not_closable = random.choice(
            [member for member in WorkloadLifecycle if member != WorkloadLifecycle.CLOSING_ALLOWED]
        )
        # in the middle, so that checking only the first or only the last account isn't enough
        lifecycles = [WorkloadLifecycle.CLOSING_ALLOWED, not_closable, WorkloadLifecycle.CLOSING_ALLOWED]

        actual = workload_info_is_protected(lifecycles_of_all_accounts=lifecycles)

        assert actual is True

    def test_When_every_account_may_be_closed__Then_not_protected(self):
        lifecycles = [WorkloadLifecycle.CLOSING_ALLOWED] * random.randint(1, 3)  # 3 is an arbitrary upper bound

        actual = workload_info_is_protected(lifecycles_of_all_accounts=lifecycles)

        assert actual is False
