SELECT t.name AS technician, s.hour, v.id, c.name AS customer, c.area,
       v.appliance, s.finalized, s.reason
FROM schedule s
JOIN technicians t ON t.id = s.technician_id
JOIN visits v ON v.id = s.visit_id
JOIN customers c ON c.id = v.customer_id
WHERE s.service_date = (now() AT TIME ZONE 'Asia/Kolkata')::date + 1
ORDER BY t.name, s.hour;
