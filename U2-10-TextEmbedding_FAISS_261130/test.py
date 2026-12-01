import numpy as np

list_1 = [1,2]
list_2 = [10,20]
print(list_1 + list_2,  list_1[0])


n_list_1 = np.array(list_1)
n_list_2 = np.array(list_2)
print(n_list_1 + n_list_2, n_list_1[0], n_list_1.shape)


n_list_2dim = np.array([
    [1,2,3],
    [10,11,12]
])
print(n_list_2dim)
print(n_list_2dim.shape, n_list_2dim.shape[1])

a = [
    [1,2],
    [3,4]
]
b = [
    [5,6],
    [7,8]
]
# (1*5)+(2*7) , (1*6)+(2*8)
# (3*5)+(4*7), (3*6) + (4*8)

a[0][0]*b[0][0] + a[0][0]*b[0][1] , a[0]*b[1]  

aa = np.array(a)
bb = np.array(b)

aa.dot(b)
aa @ bb