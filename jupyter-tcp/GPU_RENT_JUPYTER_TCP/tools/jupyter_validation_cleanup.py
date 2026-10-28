"""Host-only verification cleanup: uncertainty must retain protection/fail closed."""


def may_terminate_workers(*,policy_attempted,status):
    # An activation/creation timeout can hide committed work. A missing Rental ID
    # is not proof of absence. Failed runs also retain pending-upload protection.
    return status=='PASS' or not policy_attempted


def confirm_fixture_stops(client,stopper,fixtures,*,attempts=2):
    if attempts not in (1,2): raise ValueError('Cleanup retry bound must be one or two')
    results=[];unconfirmed=[]
    for fixture in list(fixtures):
        row=dict(fixture);row.update(confirmed_stopped=False,errors=[])
        for attempt in range(attempts):
            row['attempts']=attempt+1
            try:
                identifier=fixture['container_id']
                if not identifier:
                    # An Engine create response may have been lost. Exact name,
                    # namespace/labels and runtime identity are still mandatory.
                    container=stopper._lookup(fixture['rental_id'])
                    if container is None:
                        row.update(confirmed_stopped=True,confirmed_absent=True)
                        break
                    stopper._check_runtime(fixture['rental_id'],fixture['runtime_id'],container)
                    identifier=container.id
                    fixture['container_id']=identifier;row['container_id']=identifier
                stopper.stop_runtime(fixture['rental_id'],fixture['runtime_id'],identifier)
                container=client.containers.get(identifier)
                container.reload()
                stopper._check_runtime(fixture['rental_id'],fixture['runtime_id'],container)
                state=container.attrs.get('State',{})
                if (state.get('Running') is not False or state.get('Pid')!=0
                        or state.get('Status') not in ('created','exited','dead')):
                    raise RuntimeError('Physical stop was not confirmed')
                row['confirmed_stopped']=True
                break
            except Exception as exc:
                row['errors'].append(type(exc).__name__+': '+str(exc)[:200])
        results.append(row)
        if not row['confirmed_stopped']: unconfirmed.append(dict(fixture))
    return {'all_confirmed':not unconfirmed,'results':results,'unconfirmed':unconfirmed}
