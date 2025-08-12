# Start/Stop EC2 periodically and Enable/Disable CloudWatch alarms.

# This function allows you to create startup/stop routines for EC2 Instances on different days and times.

import boto3
import botocore
import os
from datetime import time, datetime, timedelta

# Define AWS Region
REGIONS_AWS = os.environ['REGIONS']
REGIONS = REGIONS_AWS.replace(' ', '')
AWS_REGIONS = REGIONS.split(',')

# Define Disable/Enable 
ALARMS_MANAGER = os.environ['ALARMS_MANAGER']

DAYS = [
    'Sunday',
    'Monday',
    'Tuesday',
    'Wednesday',
    'Thursday',
    'Friday',
    'Saturday'
]

def safe_alarm_action(cloudwatch, action, alarm_names, max_retries=5):
    retries = 0
    while retries < max_retries:
        try:
            if action == 'disable':
                cloudwatch.disable_alarm_actions(AlarmNames=alarm_names)
            elif action == 'enable':
                cloudwatch.enable_alarm_actions(AlarmNames=alarm_names)
            return
        except botocore.exceptions.ClientError as e:
            if "Throttling" in str(e):
                sleep_time = 2 ** retries
                print(f"Throttling detected! Retrying in {sleep_time}s")
                time.sleep(sleep_time)
                retries += 1
            else:
                raise
    print(f"Failed to {action} alarms {alarm_names} after retries.")

def manage_alarms(list_alarms, instance_id, action, cloudwatch):
    print(f'----------------------------------------')
    print(f'Checking alarms for {instance_id}.')
    alarms_to_manage = [
        alarms['AlarmName']
        for alarms in list_alarms
        for dimensions in alarms['Dimensions']
        if dimensions['Name'] == 'InstanceId' and dimensions['Value'] == instance_id
    ]
    print(f"Found {len(alarms_to_manage)} alarms to {action}")
    for i in range(0, len(alarms_to_manage), 100):
        batch = alarms_to_manage[i:i+100]
        safe_alarm_action(cloudwatch, action, batch)
        print(f"Alarms {batch} have been {action}d.")
    print(f'----------------------------------------')

def lambda_handler(event, context):

    print(f'----------------------------------------')

    # Get current time (UTC-3) in format H:M
    current_time = datetime.now()-timedelta(hours=3)
    current_time_local = current_time.strftime("%H:%M")
    print(f'Current time: {current_time_local}')
    
    # Get current day in format 'Saturday'
    current_day = current_time.strftime("%A")
    print(f'Current day: {current_day}')
    	
    # Find all the instances that are tagged with Scheduled:Active
    filters = [{
            'Name': 'tag:Scheduled',
            'Values': ['Active']
        }
    ]

    # Iterate over each region
    for region in AWS_REGIONS:

        # Define EC2 client connection
        ec2 = boto3.client('ec2', region_name=region)

        # Define CloudWatch client connection
        cloudwatch = boto3.client('cloudwatch', region_name=region)

        # Set empty lists
        all_alarms = []
        stop_instances = []   
        start_instances = []
        cw_next_token = None

        # Get all account alarms
        while True:
            if cw_next_token:
                response  = cloudwatch.describe_alarms(NextToken=cw_next_token)
            else:
                response  = cloudwatch.describe_alarms()

            all_alarms.extend(response['MetricAlarms'])

            cw_next_token = response.get('NextToken')
            
            if not cw_next_token:
                break

        # Search all the instances which contains scheduled filter 
        reservations = ec2.describe_instances(Filters=filters)

        # Check if there are reservations
        if len(reservations['Reservations']) > 0:
            
            # Locate all instances that are tagged to start or stop.
            for instances in reservations['Reservations']:
                
                for instance in instances['Instances']:

                    instance_id = instance['InstanceId']
                    instance_tags = instance['Tags']
                    instance_state = instance['State']['Name']

                    print(f'----------------------------------------')
                    print(f'Checking instance: {instance_id} in {region}.')
                    
                    period = []
                    i = 0
                    j = 0
                    scheduled = 'Inactive'
    
                    for tag in instance_tags:
                        if 'Scheduled' in tag['Key']:
                            scheduled = tag['Value'].strip()
                    
                    print(f'Scheduled: {scheduled}')
    
                    if scheduled == 'Active':
                    
                        # Get all Period tag keys (e.g. Period-1, Period-2, ...)
                        for tag in instance_tags:
                            if 'Period' in tag['Key']:
                                tag_key = tag['Key'].strip()
                                period.append(tag_key.split('-')[1])
                                i = i+1
                        
                        # Get all Period tag values (e.g. Sunday-Saturday, Monday-Friday, ...)
                        while j < i:
                            for tag in instance_tags:
                                if tag['Key'].strip() == 'Period-' + str(period[j]):
                                    numPeriod = tag['Value'].strip()       
                                    print(f'Period-{period[j]}: {numPeriod}')
                                    day = numPeriod.split('-')
                                    # print(f'Days: {day}')
                
                            # Add instance in array to stop
                            for tag in instance_tags:
                                if tag['Key'].strip() == 'ScheduleStop-' + str(period[j]):
    
                                    # Checks if the period has a range of days
                                    if len(day) > 1:
    
                                        # Check if the current day is within the period
                                            if DAYS.index(current_day) in range(DAYS.index(day[0]), DAYS.index(day[1]) + 1):
                                                print(f'{current_day} is on Stop Period-{period[j]}')
                                                
                                                if tag['Value'].strip() == current_time_local:
                                                    print(f'{instance_id} is on the Stop time')

                                                    if instance_state == 'running':
                                                        stop_instances.append(instance_id)
                                                    else:
                                                        print(f'The instance {instance_id} was not added to the stop list because its state is: {instance_state}.')    
                                            else:
                                                print(f'{current_day} is not on Stop Period-{period[j]}')
                                    else:
    
                                        # Checks if the period has a sigle day
                                        if current_day == day[0]:
                                            print(f'{current_day} is on Stop Period-{period[j]}')

                                            if tag['Value'].strip() == current_time_local:
                                                print(f'{instance_id} is on the Stop time')

                                                if instance_state == 'running':
                                                    stop_instances.append(instance_id)
                                                else:
                                                    print(f'The instance {instance_id} was not added to the stop list because its state is: {instance_state}.')    
                                            
                            # Add instance in array to start
                            for tag in instance_tags:
                                if tag['Key'].strip() == 'ScheduleStart-' + str(period[j]):
    
                                    # Checks if the period has a range of days  
                                    if len(day) > 1:
    
                                        # Check if the current day is within the period  
                                        if DAYS.index(current_day) in range(DAYS.index(day[0]), DAYS.index(day[1]) + 1):
                                            print(f'{current_day} is on Start Period-{period[j]}')
                                            
                                            if tag['Value'].strip() == current_time_local:
                                                print(f'{instance_id} is on the Start time')

                                                if instance_state == 'stopped':
                                                    start_instances.append(instance_id)
                                                else:
                                                    print(f'The instance {instance_id} was not added to the start list because its state is: {instance_state}.')   
                                        else:
                                            print(f'{current_day} is not on Start Period-{period[j]}')
                                    else:
                                        # Checks if the period has a sigle day
                                        if current_day == day[0]:
                                            print(f'{current_day} is on Start Period-{period[j]}')

                                            if tag['Value'].strip() == current_time_local:
                                                print(f'{instance_id} is on the Start time')

                                                if instance_state == 'stopped':
                                                    start_instances.append(instance_id)
                                                else:
                                                    print(f'The instance {instance_id} was not added to the start list because its state is: {instance_state}.')
                            j = j+1
            
        # shut down all instances tagged to stop. 
        if len(stop_instances) > 0:
            print(f'----------------------------------------')
            if ALARMS_MANAGER == 'True':
                for inst in stop_instances:
                    manage_alarms(all_alarms, inst, 'disable', cloudwatch)
            try:
                # perform the shutdown
                stop = ec2.stop_instances(InstanceIds=stop_instances)
                print(f'----------------------------------------')
                print(stop)

            except Exception as e:
                print(f'[Cannot start instance!] {e}')
            
                if ALARMS_MANAGER == 'True':
                    for inst in stop_instances:
                        manage_alarms(all_alarms, inst, 'enable', cloudwatch)
        else:
            print(f'----------------------------------------')
            print(f'No instances to shutdown in {region}.')
            
        # start instances tagged to start. 
        if len(start_instances) > 0:
            print(f'----------------------------------------')
            if ALARMS_MANAGER == 'True':
                for inst in start_instances:
                    manage_alarms(all_alarms, inst, 'enable', cloudwatch)
            try:
                # perform the start
                start = ec2.start_instances(InstanceIds=start_instances)
                print(f'----------------------------------------')
                print(start)
 
            except Exception as e:
                print(f'[Cannot start instance!] {e}')

                if ALARMS_MANAGER == 'True':
                    for inst in start_instances:
                        manage_alarms(all_alarms, inst, 'enable', cloudwatch)
        else:
            print(f'----------------------------------------')
            print(f'No instances to start in {region}.')
    
    print(f'----------------------------------------')
    
    return 'Success!'